# Guideline catalog

The supervisory guidance and AI-risk frameworks the accelerator can assess models against. The
`guideline` column is the file name (without `.pdf`) and the key used everywhere: the guideline
UC functions, the app's guideline picker, pre-validation results and rule packs.

To add or update a guideline, add a row here and put the PDF in the `guidelines` volume
(`/Volumes/<catalog>/<registry_schema>/guidelines/raw/<guideline>.pdf`), or in `guidelines/pdfs/`
before deploying. Then run **load guidelines**. Keep superseded editions as their own rows with
`status = superseded`, so that a model can be compared across editions.

PDFs are not committed to this repository. Download each one from its source.

| guideline | title | regulator | jurisdiction | published | effective | status | supersedes | source |
|---|---|---|---|---|---|---|---|---|
| CA_OSFI_E-23_Model-Risk-Management_2027 | Guideline E-23 — Model Risk Management | OSFI | Canada | 2025-09-11 | 2027-05-01 | current | CA_OSFI_E-23_Model-Risk-Management_2017 | https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/guideline-e-23-model-risk-management-2027 |
| CA_OSFI_E-23_Model-Risk-Management_2017 | Guideline E-23 — Enterprise-Wide Model Risk Management for Deposit-Taking Institutions | OSFI | Canada | 2017-09 | | superseded | | https://www.osfi-bsif.gc.ca |
| US_Fed_SR-26-2_Revised-MRM-Guidance_2026 | SR 26-2 — Revised Guidance on Model Risk Management | Federal Reserve | United States | 2026-04-17 | | current | US_Fed_SR-11-7_Model-Risk-Management_2011 | https://www.federalreserve.gov/supervisionreg/srletters/SR2602a1.pdf |
| US_OCC_Bulletin-2026-13_Revised-MRM-Guidance | Bulletin 2026-13 — Model Risk Management: Revised Guidance | OCC | United States | 2026-04-17 | | current | | https://www.occ.gov/news-issuances/bulletins/2026/bulletin-2026-13a.pdf |
| US_Fed_SR-11-7_Model-Risk-Management_2011 | SR 11-7 — Guidance on Model Risk Management | Federal Reserve | United States | 2011-04-04 | | superseded | | https://www.federalreserve.gov/supervisionreg/srletters/sr1107.htm |
| US_Fed_SR-11-7-Attachment_Model-Risk-Management_2011 | SR 11-7 Attachment — Supervisory Guidance on Model Risk Management | Federal Reserve / OCC | United States | 2011-04-04 | | superseded | | https://www.federalreserve.gov/supervisionreg/srletters/sr1107a1.pdf |
| UK_PRA_SS1-23_Model-Risk-Management_Apr2026 | SS1/23 — Model risk management principles for banks (April 2026) | PRA | United Kingdom | 2026-04 | 2026-04-23 | current | UK_PRA_SS1-23_Model-Risk-Management_May2023 | https://www.bankofengland.co.uk |
| UK_PRA_SS1-23_Model-Risk-Management_May2023 | SS1/23 — Model risk management principles for banks (May 2023) | PRA | United Kingdom | 2023-05 | | superseded | | https://www.bankofengland.co.uk |
| EU_ECB_Guide-to-Internal-Models_2024 | Guide to internal models (consolidated) | ECB | European Union | 2024-02-19 | | current | | https://www.bankingsupervision.europa.eu |
| EU_AI-Act_Reg-2024-1689 | Regulation (EU) 2024/1689 — Artificial Intelligence Act | European Union | European Union | 2024 | | current | | https://eur-lex.europa.eu |
| SG_MAS_AI-Model-Risk-Management_2024 | AI Model Risk Management — Observations from a Thematic Review | MAS | Singapore | 2024-12-05 | | current | | https://www.mas.gov.sg |
| SG_MAS_FEAT-Principles | Principles to Promote Fairness, Ethics, Accountability and Transparency (FEAT) | MAS | Singapore | | | current | | https://www.mas.gov.sg |
| AU_APRA_CPS-220_Risk-Management | Prudential Standard CPS 220 — Risk Management | APRA | Australia | | | current | | https://www.apra.gov.au |
| AU_APRA_Letter-to-Industry-on-AI_Apr2026 | Letter to Industry on Artificial Intelligence | APRA | Australia | 2026-04-30 | | current | | https://www.apra.gov.au |
| JP_FSA_Principles-for-Model-Risk-Management_2021_EN | Principles for Model Risk Management (provisional English translation) | JFSA | Japan | 2021-11-12 | | current | | https://www.fsa.go.jp/en/news/2021/20211112/pdf_01.pdf |
| JP_FSA_Principles-for-Model-Risk-Management_2021_JA | モデル・リスク管理に関する原則 (Japanese original) | JFSA | Japan | 2021-11-12 | | current | | https://www.fsa.go.jp/news/r3/ginkou/20211112/pdf_02.pdf |
| BR_BCB_Resolucao-CMN-4557_Risk-Management_2017 | Resolução CMN nº 4.557/2017 — estrutura de gerenciamento de riscos e de capital | BCB | Brazil | 2017 | | current | | https://normativos.bcb.gov.br |
| BR_BCB_Modelo-Interno-Risco-Mercado | Informações sobre o Modelo Interno de Risco de Mercado (market-risk models only) | BCB | Brazil | | | current | | https://www.bcb.gov.br |
| ZA_PA_G9-2022_Credit-Risk-Models_2022 | Guidance Note G9/2022 — Matters related to the credit risk models of banks | Prudential Authority | South Africa | 2022-08-01 | | current | | https://www.resbank.co.za |
| INTL_NIST_AI-RMF-1.0 | AI Risk Management Framework 1.0 (AI 100-1) | NIST | International | 2023-01 | | current | | https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-1.pdf |
