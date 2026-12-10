# Use cases

[← Back to the README](../README.md)

The business rules of the two domains the platform runs: customer support (refunds and replacements) and HR payroll (read-only salary checks).

## Customer support use case

Refunds and replacements for orders, handled by a support agent with the customer's account open (`context.customer_id`).

| Rule | Behaviour |
| --- | --- |
| Business "no" is not a failure | No policy for the category (furniture refunds), outside the window, not delivered, a reason the policy does not cover: the run **completes** and the customer is emailed the reason |
| Customer-ready explanations | The eligibility checks return an `explanation` written from the failed checks, e.g. *"We cannot offer a refund for order ORD-1002 (Echo Noise-Cancelling Headphones). Your order was delivered 45 days ago; a refund is only possible within 10 days of delivery."* The planner puts it in the email |
| Reasons | `damaged_on_arrival`, `defective`, `changed_mind`, or `other` (not arrived yet, wrong size, ...). `other` is answered by the policy check rather than treated as missing information |
| Order ownership | `get_order` needs the customer ID and refuses another customer's order, with the same message as a missing order (it does not reveal that the order exists). The run fails at step 1: nothing is paid or sent |
| Money and shipments | Refunds and replacements are high-risk: they always wait for a supervisor, and the refund amount comes only from `calculate_refund_amount` |

Known limits, by design for this demo: when no customer is open, a customer ID written in the request is accepted, because the user is a signed-in support agent (a customer-facing chatbot would take it from the customer's login instead). When a reviewer rejects a refund, the run ends as `rejected` without emailing the customer; the agent follows up.

## HR/payroll use case

Salary questions, answered read-only: the plan fetches the employee, the payroll record and the salary structure in effect for the month, calculates the expected pay and compares. For E102 in December 2025 the answer is *"E102 was underpaid by INR 14,100.00 in 2025-12: credited INR 70,300.00, expected INR 84,400.00. Payroll applied grade G3, but grade G4 was in effect."* No payroll tool can pay, correct or change a salary.

| Rule | Behaviour |
| --- | --- |
| Privacy in requests | Personal data typed into a request is replaced with labels (`[PAN]`, `[BANK_ACCOUNT]`, ...) before the model sees it, and only the redacted text is stored. A test scans every PostgreSQL table and checkpoint for the demo employees' bank, PAN and email values |
| Privacy in tool outputs | Payroll tools return only what the analysis needs; bank account and PAN numbers never leave the HR system's API |
| Self-service | Demo user Arjun (`demo-employee-arjun`) is employee E102. His employee ID comes from the sign-in, never from the request body. The `employee` role has the same read-only payroll tools as an HR analyst |
| Own records only | Three layers: (1) Python looks for any other employee ID in the request text, without relying on the model, and stops with *"You can only ask about your own records"*; (2) the validator rejects any plan that names another employee or takes the employee ID from another step (`outside_scope`), including hand-written plans sent to `POST /runs`; (3) employees see only the runs they started, and another person's run returns `404` |
| One month at a time | *"November and December both look wrong"* stops before planning: *"Please ask about one month at a time; the request mentions 2025-11, 2025-12"*. A month mentioned only for comparison (*"less than in November"*) does not count |
| Not done, said clearly | *"Check her salary and pay her the difference"*: the check runs, and the answer adds *"Not done by this platform: pay her the difference"* |

Known behaviour, by design: an unknown employee (E105) or a month with no payroll record (E102, 2025-10) is planned normally and the run **fails** at the lookup with a clear error (*"Employee 'E105' not found"*, *"Payroll record 'E102 2025-10' not found"*). The planner never sees business records, so it cannot know in advance whether a record exists.

## Demo data

| Scenario | Data |
| --- | --- |
| Replacement or refund, eligible | Customer `C001`, order `ORD-1001`: laptop bought 10 days ago, delivered 4 days ago, INR 72,000 (above the approval threshold) |
| Replacement, outside window | Customer `C002`, order `ORD-1002`: headphones delivered 45 days ago |
| Replacement, not delivered | Customer `C003`, order `ORD-1003`: chair still shipping |
| Payroll discrepancy | Employee `E102` was promoted from G3 to G4 on 2025-12-01, but December 2025 payroll still applied G3 (INR 70,300 credited instead of 84,400) |
| Payroll, correct with unpaid leave | Employee `E103`, December 2025, 2 loss-of-pay days |

Order dates are stored as "days ago" so the demos stay inside their policy windows whenever the project is run. The electronics refund policy (`POL-RFND-ELEC`) allows refunds within 10 days of delivery for damaged, defective or wrong items (full refund) and for a change of mind (10% restocking fee).
