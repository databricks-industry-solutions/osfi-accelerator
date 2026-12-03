---
name: mrm-security-assessment
description: Draft the pre-deployment cybersecurity and operational risk assessment for one served model (OSFI B-13 and E-21, as E-23 3.5 asks) from the MRM registry's native evidence - endpoint access, AI Gateway guardrails, logging, rate limits, external providers, change control, contingency - and list what the security officer must attest. Use when asked for a model's security assessment, a B-13 or E-21 review, or before a high-risk model is approved for production.
---

# MRM security assessment

Draft the pre-deployment risk assessment for one served model. It states what the platform shows,
names each gap, and leaves the judgement to the security officer, who records the attestation in the
MRM app. Never mark a control as satisfied without evidence from the registry.

## Inputs

- **Registry**: the catalog and schema of the MRM registry (for example `main.mrm_registry`).
- **Model**: the model key (the Unity Catalog model name, for example `main.credit.pd_classifier`).

## Gather (read-only)

1. `SELECT <registry>.security_evidence('<model key>')`: the native evidence, its deployment
   findings and any existing security attestation.
2. `SELECT <registry>.get_signoff('<model key>')`: where the model is in sign-off.
3. Optional: who uses it, from `<registry>.model_consumers` (`WHERE model_key = '<model key>'`).

If the model is not served, say so: this assessment is for production deployment.

## Write

One section per area, each with: what the evidence shows, the gap (if any), and the question for
the security officer.

1. **Access**: who can query the endpoint; whether all users can.
2. **Input and output protection**: AI Gateway safety and PII guardrails (required for GenAI models
   and external providers).
3. **Monitoring and logging**: inference logging; breach alerts.
4. **Abuse and capacity**: rate limits.
5. **Third parties (B-10)**: the external provider, if any.
6. **Change control and resilience**: the deployment job and its last run; the contingency
   (fallback).
7. **Open findings**: each deployment finding from the registry, by rule.
8. **For attestation**: the list of items the security officer must confirm or accept, with any
   compensating controls proposed.

Mark it "DRAFT — for security officer review". Use "unknown" where the evidence says unknown (for
example, endpoint permissions the registry could not read); do not assume.

## Hand off

The security officer records the attestation on the model's page in the MRM app (**Record a
decision**, role **Security attestation**: approve, approve with conditions, or reject), or with
`POST /api/signoff/decisions` and `"role": "security"`. Where the tier policy sets
`security_attestation: block`, an approver cannot approve the served version until it exists. The
skill never records the attestation itself.
