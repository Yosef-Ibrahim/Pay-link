"""P1 wallet tests, including hard case 4 (two parallel holds, one wallet)."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from threading import Barrier, Thread
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

import paylink.models  # noqa: F401  (registers every table)
from paylink.audit import AuditRecord
from paylink.database import Base
from paylink.modules.accounts_wallet.service import (
    InsufficientFunds,
    WalletNotFound,
    WalletService,
)


def test_top_up_and_balance_come_from_the_ledger(session: Session) -> None:
    wallet = WalletService(session).open_wallet(owner_type="customer", owner_id=uuid4())
    service = WalletService(session)

    service.top_up(wallet.id, Decimal("100.00"))

    balance = service.balance(wallet.id)
    assert balance.total == Decimal("100.00")
    assert balance.held == Decimal("0.00")
    assert balance.available == Decimal("100.00")


def test_hold_moves_money_from_available_to_held(session: Session) -> None:
    service = WalletService(session)
    wallet = service.open_wallet(owner_type="customer", owner_id=uuid4())
    service.top_up(wallet.id, Decimal("100.00"))

    service.hold(wallet.id, Decimal("60.00"))

    balance = service.balance(wallet.id)
    assert balance.total == Decimal("100.00")
    assert balance.held == Decimal("60.00")
    assert balance.available == Decimal("40.00")


def test_hold_above_available_balance_is_refused(session: Session) -> None:
    service = WalletService(session)
    wallet = service.open_wallet(owner_type="customer", owner_id=uuid4())
    service.top_up(wallet.id, Decimal("10.00"))

    with pytest.raises(InsufficientFunds):
        service.hold(wallet.id, Decimal("10.01"))

    assert service.balance(wallet.id).held == Decimal("0.00")


def test_release_frees_the_hold_and_capture_takes_the_money(session: Session) -> None:
    service = WalletService(session)
    wallet = service.open_wallet(owner_type="customer", owner_id=uuid4())
    service.top_up(wallet.id, Decimal("100.00"))
    service.hold(wallet.id, Decimal("30.00"))

    service.release(wallet.id, Decimal("30.00"))
    assert service.balance(wallet.id).available == Decimal("100.00")

    service.hold(wallet.id, Decimal("30.00"))
    service.capture(wallet.id, Decimal("30.00"))
    balance = service.balance(wallet.id)
    assert balance.total == Decimal("70.00")
    assert balance.held == Decimal("0.00")
    assert balance.available == Decimal("70.00")


def test_refund_and_commission_are_ledger_credits(session: Session) -> None:
    service = WalletService(session)
    wallet = service.open_wallet(owner_type="agent", owner_id=uuid4())

    service.refund(wallet.id, Decimal("20.00"))
    service.credit_commission(wallet.id, Decimal("1.00"))

    assert service.balance(wallet.id).total == Decimal("21.00")


def test_unknown_wallet_is_reported(session: Session) -> None:
    with pytest.raises(WalletNotFound):
        WalletService(session).balance(uuid4())


def test_top_up_rejects_invalid_amounts(session: Session) -> None:
    service = WalletService(session)
    wallet = service.open_wallet(owner_type="customer", owner_id=uuid4())

    for amount in (Decimal("0.00"), Decimal("-5.00"), Decimal("1.005"), Decimal("NaN")):
        with pytest.raises(ValueError):
            service.top_up(wallet.id, amount)

    assert service.balance(wallet.id).total == Decimal("0.00")


def test_hold_on_unknown_wallet_is_reported(session: Session) -> None:
    with pytest.raises(WalletNotFound):
        WalletService(session).hold(uuid4(), Decimal("10.00"))


def test_money_movement_writes_an_audit_record(session: Session) -> None:
    service = WalletService(session)
    wallet = service.open_wallet(owner_type="customer", owner_id=uuid4())
    service.top_up(wallet.id, Decimal("50.00"))

    records = session.query(AuditRecord).filter(AuditRecord.wallet_id == wallet.id).all()
    assert len(records) == 1
    assert records[0].actor == "customer"
    assert "50.00" in records[0].reason


@pytest.fixture
def file_session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    """A file database where every transaction starts with BEGIN IMMEDIATE.

    That makes writers serial, so the test can prove the hold guard really
    protects the balance. PostgreSQL uses ``SELECT ... FOR UPDATE`` instead.
    """
    engine = create_engine(
        f"sqlite:///{tmp_path / 'wallet.sqlite'}",
        connect_args={"timeout": 30},
    )

    @event.listens_for(engine, "begin")
    def _begin_immediate(connection) -> None:  # type: ignore[no-untyped-def]
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


def test_hard_case_4_parallel_holds_never_overdraw(
    file_session_factory: sessionmaker[Session],
) -> None:
    with file_session_factory() as setup:
        wallet = WalletService(setup).open_wallet(owner_type="customer", owner_id=uuid4())
        WalletService(setup).top_up(wallet.id, Decimal("100.00"))
        setup.commit()
        wallet_id = wallet.id

    barrier = Barrier(2)
    outcomes: list[str] = []

    def hold_sixty() -> None:
        with file_session_factory() as thread_session:
            barrier.wait()
            try:
                WalletService(thread_session).hold(wallet_id, Decimal("60.00"))
                thread_session.commit()
                outcomes.append("held")
            except InsufficientFunds:
                thread_session.rollback()
                outcomes.append("rejected")

    threads = [Thread(target=hold_sixty) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    with file_session_factory() as check:
        balance = WalletService(check).balance(wallet_id)

    assert sorted(outcomes) == ["held", "rejected"]
    assert balance.held == Decimal("60.00")
    assert balance.available == Decimal("40.00")
    assert balance.available >= Decimal("0.00")
