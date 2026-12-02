# Guideline functions

The parsed guideline corpus is read through three Unity Catalog table functions in
`<catalog>.<registry_schema>`. The **load guidelines** job creates them from the PDFs in the
`guidelines` volume and the catalog in `guidelines/MANIFEST.md`.

| Function | Returns | Use |
|---|---|---|
| `list_guidelines()` | `guideline_name, title, regulator, jurisdiction, status, n_sections, n_elements` | Always call first. It is the only valid source of `guideline_name` values |
| `get_guideline_sections(guideline_name STRING)` | `section_id, section_title, page_id, n_elements` | The table of contents |
| `get_guideline_section(guideline_name STRING, section INT)` | `element_id, content, page_id` | The text of one section. Cite `element_id`s from here |

## Naming

`guideline_name` is the PDF's file name without the extension, in the form
`<REGION>_<BODY>_<DOCUMENT>_<YEAR>`, for example `CA_OSFI_E-23_Model-Risk-Management_2027` or
`US_Fed_SR-26-2_Revised-MRM-Guidance_2026`. Superseded editions are separate entries with
`status = superseded`. Use one only when the user asks for it, or to compare editions.

## In Genie Code

Add the three functions as **Unity Catalog Function** MCP connectors
(**Customizations → Connectors → Add MCP Servers**). If they are not available as tools, run the
same calls as SQL in a cell, for example:

```sql
SELECT * FROM <catalog>.<registry_schema>.list_guidelines();
SELECT * FROM <catalog>.<registry_schema>.get_guideline_section(
  'CA_OSFI_E-23_Model-Risk-Management_2027', 38);
```
