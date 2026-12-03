# Model Risk Appetite Statement — Example Financial Group (SYNTHETIC)

> **Synthetic sample.** Example Financial Group is fictional. This statement exists to show how the
> accelerator turns a published risk appetite into measurable limits; it is not guidance, and it
> describes no real institution. Replace it with your board-approved statement.

Approved by the Board Risk Committee: 2026-11-01 (synthetic). Owner: Chief Risk Officer.
Effective until superseded. Version 2026.1.

## 1. Purpose

The Board sets the amount of model risk the Group is willing to accept in pursuit of its strategy,
in line with OSFI Guideline E-23 Principle 1.2. Section 4 states that appetite as limits that are
measured from the model inventory and reported to the Board each quarter.

## 2. Scope

All models in the Group model inventory: internally developed, vendor and open-source, including
AI/ML and generative AI models.

## 3. Appetite in brief

The Group has **no appetite** for unapproved high-risk models in production, for overdue model
reviews, or for unresolved monitoring breaches. It has a **low appetite** for high residual risk
in its most material models and for reliance on third-party models.

## 4. Limits

| Ref | Limit | Measure | Limit | When exceeded |
|---|---|---|---|---|
| 4.1 | Tier 1 models in production without a current approval | count | 0 | **Block**: no further tier 1 approvals until a remediation plan is recorded |
| 4.2 | Models past their scheduled review date | count | 0 | Alert the CRO |
| 4.3 | Tier 1 models whose approved residual risk is high | count | at most 2 | **Block**: no further tier 1 approvals until a remediation plan is recorded |
| 4.4 | Models with a breached monitoring threshold | count | 0 | Alert the CRO |
| 4.5 | Vendor models as a share of tier 1 models | share | at most 30% | Alert the CRO |
| 4.6 | Conditional approvals open for more than 180 days | count | 0 | Alert the CRO |
| 4.7 | Served models with a high-severity evidence gap | count | 0 | Alert the CRO |

## 5. Escalation and remediation

When a limit is exceeded, the CRO records a remediation plan with an owner and due date. A limit
marked **Block** prevents further approvals in its scope until that plan is recorded. The Board
Risk Committee reviews every exceedance at its next meeting.
