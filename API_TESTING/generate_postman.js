const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const openapi = JSON.parse(fs.readFileSync(path.join(root, "openapi.json"), "utf8"));
const postmanDir = path.join(__dirname, "postman");
fs.mkdirSync(postmanDir, { recursive: true });

const folderNames = {
  health: "Other APIs",
  customers: "Users",
  wallets: "Users",
  agents: "Admin",
  "biller catalog": "Main Features",
  "biller catalog administration": "Admin",
  payments: "CRUD Operations",
  inquiries: "Main Features",
  "biller callbacks": "Main Features",
  refunds: "CRUD Operations",
  reports: "Reports",
  reconciliation: "Reports",
  configuration: "Admin",
};

const folders = {};
function folderFor(tag) {
  const name = folderNames[tag] || "Other APIs";
  if (!folders[name]) folders[name] = [];
  return folders[name];
}

function variablesFor(pathTemplate) {
  const vars = [];
  const re = /\{([^}]+)\}/g;
  let match;
  while ((match = re.exec(pathTemplate))) vars.push(match[1]);
  return vars;
}

function exampleBody(operation) {
  const content = operation.requestBody && operation.requestBody.content;
  if (!content) return null;
  const schema = content["application/json"] && content["application/json"].schema;
  if (!schema) return null;
  const examples = {
    CustomerCreate: { verification_level: "verified" },
    VerificationUpdate: { level: "verified" },
    BlockUpdate: { blocked: true },
    WalletCreate: { owner_type: "customer", owner_id: "{{customer_id}}" },
    TopUpCreate: { amount: "100.00" },
    BillerCreate: { name: "Audit Biller", adapter_key: "audit-biller" },
    BillerUpdate: { name: "ElectroCo", active: true },
    ServiceCreate: {
      name: "Electricity",
      minimum_amount: "5.00",
      maximum_amount: "10000.00",
      required_inputs: [{ field_name: "meter_number", data_type: "string" }],
    },
    ServiceUpdate: { name: "Electricity", active: true },
    PaymentCreate: {
      customer_id: "{{customer_id}}",
      service_id: "{{service_id}}",
      amount: "100.00",
      customer_inputs: { meter_number: "12345" },
      agent_id: null,
    },
    RefundRequestBody: { reason: "Paid twice" },
    RefundReviewBody: { approve: true, reviewer: "support" },
    CallbackBody: { reference: "{{biller_reference}}", status: "paid", message: "Payment completed" },
    InquiryBody: { biller_key: "electroco", customer_inputs: { meter_number: "12345" } },
    SettlementRunRequest: { biller_key: "electroco", settlement_file: "reference,status\n{{payment_reference}},paid\n" },
    LimitsUpdate: { single_payment: { minimum: "10.00", maximum: "500.00" } },
    FeesUpdate: { commission_rate: "0.10" },
  };
  const ref = schema.$ref;
  if (ref) {
    const name = ref.split("/").pop();
    if (examples[name]) return examples[name];
  }
  return {};
}

for (const [pathTemplate, pathItem] of Object.entries(openapi.paths)) {
  for (const method of ["get", "post", "put", "patch", "delete"]) {
    if (!pathItem[method]) continue;
    const operation = pathItem[method];
    const tag = (operation.tags && operation.tags[0]) || "Other";
    const target = folderFor(tag);
    const headers = [{ key: "Accept", value: "application/json" }];
    if (operation.requestBody) headers.push({ key: "Content-Type", value: "application/json" });
    if (
      pathTemplate.startsWith("/admin") ||
      tag === "reports" ||
      tag === "reconciliation" ||
      tag === "refunds"
    ) {
      headers.push({ key: "X-Admin-Token", value: "{{admin_token}}" });
    }
    if (pathTemplate === "/payments") {
      headers.push({ key: "Idempotency-Key", value: "{{$guid}}" });
    }

    const item = {
      name: operation.summary || `${method.toUpperCase()} ${pathTemplate}`,
      request: {
        method: method.toUpperCase(),
        header: headers,
        url: {
          raw: "{{base_url}}" + pathTemplate,
          host: ["{{base_url}}"],
          path: pathTemplate.split("/").filter(Boolean),
        },
        description: operation.description || operation.summary || `Executes ${method.toUpperCase()} ${pathTemplate}`,
      },
      response: [],
    };

    if (method !== "get" && operation.requestBody) {
      const body = exampleBody(operation);
      item.request.body = { mode: "raw", raw: JSON.stringify(body, null, 2), options: { raw: { language: "json" } } };
    }

    target.push(item);
  }
}

const mockFolder = [];
const mockItems = [
  ["ElectroCo Mock Health", "GET", "http://mock-electroco:8000/health", null],
  ["ElectroCo Mock Inquiry", "POST", "http://mock-electroco:8000/inquiries", { service: "electricity", customer: { meter_number: "12345" } }],
  ["ElectroCo Mock Payment", "POST", "http://mock-electroco:8000/payments", { service: "electricity", customer: { meter_number: "12345" }, payment_reference: "audit-payment", amount: "100.00" }],
  ["ElectroCo Mock Payment Query", "GET", "http://mock-electroco:8000/payments/{{biller_reference}}", null],
  ["ElectroCo Mock V2 Inquiry", "POST", "http://mock-electroco:8000/v2/inquiries", { customer_data: { meter_number: "12345" } }],
  ["ElectroCo Mock V2 Payment", "POST", "http://mock-electroco:8000/v2/payments", { client_reference: "audit-payment", amount_piasters: 10000 }],
  ["ElectroCo Mock V2 Payment Query", "GET", "http://mock-electroco:8000/v2/payments/{{biller_reference}}", null],
  ["AquaCo Mock Health", "GET", "http://mock-aquaco:8000/health", null],
  ["AquaCo Mock SOAP Inquiry", "POST", "http://mock-aquaco:8000/soap", "<Inquiry><Service>water</Service><CustomerInputs><Input>12345</Input></CustomerInputs></Inquiry>"],
  ["AquaCo Mock SOAP Payment", "POST", "http://mock-aquaco:8000/soap", "<Payment><PaymentReference>audit-aqua</PaymentReference><Amount>100.00</Amount></Payment>"],
  ["AquaCo Mock SOAP Query", "POST", "http://mock-aquaco:8000/soap", "<Query><Reference>{{biller_reference}}</Reference></Query>"],
  ["TopUpNet Mock Health", "GET", "http://mock-topupnet:8000/health", null],
  ["TopUpNet Mock Inquiry", "POST", "http://mock-topupnet:8000/inquiries", { service: "topup", customer: { phone: "201000000000" } }],
  ["TopUpNet Mock Top-up", "POST", "http://mock-topupnet:8000/topups", { service: "topup", customer: { phone: "201000000000" }, payment_reference: "audit-topup", amount: "50.00" }],
  ["TopUpNet Mock Top-up Query", "GET", "http://mock-topupnet:8000/topups/{{biller_reference}}", null],
];
for (const [name, method, url, body] of mockItems) {
  const headers = [{ key: "Content-Type", value: typeof body === "string" ? "application/soap+xml" : "application/json" }];
  if (name.includes("V2")) headers.push({ key: "X-Signature", value: "{{electroco_v2_signature}}" });
  const item = { name, request: { method, header: headers, url, description: "Mock biller service endpoint used by the PayLink integration." }, response: [] };
  if (body) item.request.body = typeof body === "string" ? { mode: "raw", raw: body } : { mode: "raw", raw: JSON.stringify(body, null, 2), options: { raw: { language: "json" } } };
  mockFolder.push(item);
}

const folderOrder = ["Authentication", "Users", "Admin", "Dashboard", "Main Features", "CRUD Operations", "Reports", "Other APIs"];
const items = folderOrder.map((name) => ({ name, item: folders[name] || [] })).filter((folder) => folder.item.length);
items.push({ name: "Internal Mock APIs", item: mockFolder });

const collection = {
  info: { name: "PayLink Complete API Collection", schema: "https://schema.getpostman.com/json/collection/v2.1.0/collection.json", description: "All application and mock-biller API routes discovered and executed in the live audit." },
  item: items,
  variable: [
    { key: "base_url", value: "http://localhost:8000" },
    { key: "admin_token", value: "replace-with-PAYLINK_ADMIN_TOKEN" },
  ],
};

fs.writeFileSync(path.join(postmanDir, "Complete_API_Collection.json"), JSON.stringify(collection, null, 2));

const environment = {
  name: "PayLink Test Environment",
  values: [
    { key: "base_url", value: "http://localhost:8000", enabled: true },
    { key: "admin_token", value: "replace-with-PAYLINK_ADMIN_TOKEN", enabled: true },
    { key: "customer_id", value: "", enabled: true },
    { key: "agent_id", value: "", enabled: true },
    { key: "wallet_id", value: "", enabled: true },
    { key: "service_id", value: "", enabled: true },
    { key: "payment_reference", value: "", enabled: true },
    { key: "biller_reference", value: "", enabled: true },
    { key: "electroco_v2_signature", value: "", enabled: true },
  ],
  _postman_variable_scope: "environment",
};
fs.writeFileSync(path.join(postmanDir, "Test_Environment.json"), JSON.stringify(environment, null, 2));
