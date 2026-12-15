-- Namma Oota Kitchens: SQLite schema for the finance data pack.
-- Every table is a cleaned copy of one tab of the sheet the client supplied.
-- Dates are ISO (YYYY-MM-DD). Money is INR, stored as REAL.

DROP TABLE IF EXISTS outlets;
CREATE TABLE outlets (
  code TEXT PRIMARY KEY, name TEXT, address TEXT, format TEXT, seats INTEGER,
  swiggy_id TEXT, zomato_id TEXT, upi_mid TEXT, card_mid TEXT,
  manager TEXT, cashiers TEXT, pos TEXT
);

DROP TABLE IF EXISTS daily_sales;
CREATE TABLE daily_sales (
  date TEXT, day TEXT, month TEXT, outlet_code TEXT, outlet TEXT, channel TEXT,
  orders INTEGER, gross REAL, discounts REAL, loyalty REAL, net_sales REAL,
  gst REAL, total_billed REAL, cash REAL, upi REAL, card REAL,
  on_credit REAL, agg_commission REAL, gst_on_commission REAL, penalties REAL,
  source_row INTEGER
);

DROP TABLE IF EXISTS payouts;
CREATE TABLE payouts (
  settlement_id TEXT PRIMARY KEY, aggregator TEXT, restaurant_id TEXT,
  period_from TEXT, period_to TEXT, orders INTEGER, net_order_value REAL,
  commission REAL, gst_on_commission REAL, penalties REAL, ads REAL, tds REAL,
  payout_expected REAL, payout_date TEXT, source_row INTEGER
);

DROP TABLE IF EXISTS payout_receipts;
CREATE TABLE payout_receipts (
  settlement_id TEXT PRIMARY KEY, aggregator TEXT, payout_date TEXT,
  expected REAL, received REAL, difference REAL, matched INTEGER
);

DROP TABLE IF EXISTS vendors;
CREATE TABLE vendors (
  vendor_id TEXT PRIMARY KEY, name TEXT, category TEXT, status TEXT, gstin TEXT,
  area TEXT, credit_days INTEGER, contact TEXT, phone TEXT, bank TEXT,
  account_no TEXT, onboarded TEXT
);

DROP TABLE IF EXISTS purchase_invoices;
CREATE TABLE purchase_invoices (
  invoice_no TEXT, invoice_date TEXT, invoice_date_raw TEXT, vendor_id TEXT,
  vendor_name_bill TEXT, gstin TEXT, bill_to TEXT, bill_to_code TEXT,
  category TEXT, description TEXT, taxable REAL, gst_rate REAL, cgst REAL,
  sgst REAL, igst REAL, invoice_total REAL, due_date TEXT, amount_paid REAL,
  balance_due REAL, status TEXT, payment_ref TEXT, source_row INTEGER
);

DROP TABLE IF EXISTS catering_invoices;
CREATE TABLE catering_invoices (
  invoice_no TEXT PRIMARY KEY, invoice_date TEXT, event_date TEXT, client TEXT,
  outlet TEXT, pax INTEGER, rate_per_plate REAL, gross REAL, discount REAL,
  net REAL, gst REAL, invoice_total REAL, credit_days INTEGER, due_date TEXT,
  source_row INTEGER
);

DROP TABLE IF EXISTS petty_cash;
CREATE TABLE petty_cash (
  date TEXT, outlet_raw TEXT, outlet TEXT, item TEXT, paid_to TEXT,
  amount REAL, bill_available TEXT, paid_by TEXT, source_row INTEGER
);

DROP TABLE IF EXISTS cash_upi_variance;
CREATE TABLE cash_upi_variance (
  date TEXT, outlet_raw TEXT, outlet TEXT, cashier TEXT, cash_pos REAL, upi_pos REAL,
  cash_counted REAL, upi_app REAL, cash_diff REAL, upi_diff REAL, net_diff REAL,
  remarks TEXT, source_row INTEGER
);

DROP TABLE IF EXISTS bank_accounts;
CREATE TABLE bank_accounts (
  account TEXT, bank TEXT, branch TEXT, account_no TEXT, ifsc TEXT, type TEXT,
  used_for TEXT, opening_balance REAL
);

DROP TABLE IF EXISTS bank_statement;
CREATE TABLE bank_statement (
  row_no INTEGER PRIMARY KEY, txn_date TEXT, value_date TEXT, narration TEXT,
  ref_no TEXT, withdrawal REAL, deposit REAL, balance REAL,
  category TEXT, party TEXT, outlet_code TEXT
);

DROP TABLE IF EXISTS vendor_payables;  -- the tab as supplied, used as a cross-check
CREATE TABLE vendor_payables (
  vendor_id TEXT, vendor_name TEXT, category TEXT, credit_days INTEGER,
  bills INTEGER, invoiced REAL, paid REAL, outstanding REAL, not_yet_due REAL,
  od_1_30 REAL, od_31_60 REAL, od_61_90 REAL, od_90_plus REAL
);

DROP TABLE IF EXISTS data_quality;
CREATE TABLE data_quality (kind TEXT, detail TEXT, count INTEGER, example TEXT);

CREATE INDEX idx_sales_month ON daily_sales(month, outlet, channel);
CREATE INDEX idx_sales_date ON daily_sales(date);
CREATE INDEX idx_payouts_date ON payouts(payout_date, aggregator);
CREATE INDEX idx_inv_vendor ON purchase_invoices(vendor_id, due_date);
CREATE INDEX idx_bank_date ON bank_statement(txn_date, category);
