# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [0.12.2] - 2027-01-02

Fixes for faults that produced wrong invoices or reported a document as valid.
**This release contains breaking changes**, listed first.

### Breaking changes
- `search_ksef_invoices` returns an object (`invoices`, `has_more`, `is_truncated`, `next_page_offset`) instead of a list.
- Input that used to give an XML is now refused: lines without `tax_lines`; amounts that contradict each other; `prepaid_amount`, `rounding_amount` or an `amount_due` that differs from the total; `rodzaj_faktury` `ZAL`, `ROZ`, `KOR_ZAL` and `KOR_ROZ`; a correction reference without `rodzaj_faktury='KOR'`; type codes that are not an ordinary invoice or a correction; a taxed foreign currency invoice without the VAT in PLN; more than 10,000 lines.
- `split_payment` must be set (`true` or `false`) for a taxed invoice above PLN 15,000 or in a foreign currency.
- `KSeFPodmiot3.role_code` has no default, and exactly one identifier is required. `KSeFPodmiotUpowazniony` requires `address` and `role_code`.
- `validate_fa2_invoice` and `validate_fa3_invoice` return `valid: false` when the XML cannot be parsed or the schema check cannot run, and when `P_15` of a VAT invoice differs from the VAT totals by more than 1.00.
- `parse_fa2_invoice` refuses a document that is not FA(2).
- `generate_peppol_invoice` requires a postal address for seller and buyer.
- Requires `mcp-einvoicing-core>=1.46.1`.

### Added
- `parse_fa3_invoice`.
- Invoice fields `cash_accounting`, `self_billing`, `split_payment`, `triangular_simplified`; options `buyer_jst`, `buyer_vat_group`.
- `delivery_date` is written as `P_6`, the billing period as `OkresFa`, the VAT in PLN as `P_14_xW` (one taxed rate).
- Third parties can carry `IDWew`, an EU VAT number, another identifier or `BrakID`, and a free role description.

### Fixed
- The test environment address is `https://api-test.ksef.mf.gov.pl/v2`, as in the KSeF OpenAPI file.
- A buyer given by `vat_id` was written as having no tax identifier.
- City, postcode and the second address line were dropped from every address.
- A credit note was written as an ordinary sale.
- Without tax lines the total `P_15` was written as 0.00.
- The search returned only the first 10 invoices. It now reads up to 2000 per call.
- The validators accepted unreadable XML and rejected correct XML with a namespace prefix. `validate_fa3_invoice` now also refuses a non UTF-8 prolog, processing instructions and discouraged characters.
- Self-billing, split payment and cash accounting were always declared as not applicable.
- The third party role descriptions were wrong, and the authorised party option never gave valid XML.
- The Peppol invoice dropped the EU VAT number of the buyer and changed the input object.
- The parser returned empty values for the creation date, the note, the second address line and the GLN, and failed for a buyer without a NIP.

---

## [0.12.1] - 2026-12-31

### Security
- `get_ksef_invoice_status` validates the session and invoice reference numbers before placing them in the KSeF API path. A value containing `../`, `?` or `#` could previously redirect the request to another endpoint of the same host.

### Changed
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.43.0`.

---

## [0.12.0] - 2026-12-31

### Fixed
- FA(2) and FA(3) invoices with a VAT category other than 23, 8 or 5% did not pass the official schema and reported the sales in the wrong total. They are now written as the schemas define them:
  - `Z`, 0% domestic: `P_13_6_1`, rate code `0 KR` (`0` in FA(2)). It was written to the taxi flat-rate total.
  - `K`, 0% intra-EU supply, and `G`, 0% export: `P_13_6_2` and `P_13_6_3`, rate codes `0 WDT` and `0 EX`. Both were refused.
  - `E`, exempt: `P_13_7`, rate code `zw`, with the legal basis in `P_19A`, `P_19B` or `P_19C`. It was written to the OSS total.
  - `O`, outside the scope of Polish VAT: `P_13_8`, rate code `np I`. It was written to the exempt total.
  - `AE`, reverse charge: `P_13_10` with rate code `oo` when the buyer has a NIP, or `P_13_9` with `np II` (services to a taxable person in another EU country) when the buyer has an EU VAT number instead. `P_18` is now 1. It was written to the 0% total, with `P_18` saying no reverse charge.
- VAT totals are written in schema order, whatever the order of `tax_lines`, and tax lines with the same rate are added up.
- The VAT amount of a correction with a negative tax amount is written. It was left out.
- `parse_fa2_invoice` reads the totals of these categories from the right fields. `net_0` and `net_exempt` were read from the taxi and OSS totals, and `vat_exemption_code` from the OSS rate.

### Added
- `exemption_legal_basis` on the invoice: `act` (default), `directive` or `other`, the kind of legal basis given in `exemption_reason`.
- `parse_fa2_invoice` returns `net_0_wdt`, `net_0_export`, `net_outside_scope`, `net_eu_services`, `net_reverse_charge`, `net_taxi`, `vat_taxi`, `net_oss` and `vat_oss`.

### Removed
- `vat_0` in the result of `parse_fa2_invoice`. It held the taxi flat-rate tax, now `vat_taxi`.

### Changed
- `generate_fa2_invoice` and `generate_fa3_invoice` refuse exempt sales without `exemption_reason`, a reverse charge without a buyer NIP or EU VAT number, category `S` with a 0% rate, and a rate or tax amount on a category that has none.
- `generate_fa2_invoice` and `generate_fa3_invoice` refuse document-level allowances and charges (`allowances_charges`, `allowances_total`, `charges_total`). They were ignored, so the invoice lines did not add up to the VAT base and the reason was not shown. The schemas have no field for them: `Rozliczenie` adjusts the amount due after `P_15`, while these amounts are already part of the VAT base. Spread an allowance over the lines as `line_allowances`, and invoice a charge as a separate line.

---

## [0.11.3] - 2026-12-30

### Fixed
- FA(2) and FA(3) invoice lines write the total of the line allowances to `P_10`, the field for discounts that are not part of the net unit price. `line_allowances` was ignored, so the discount did not appear on the invoice. Up to 8 decimals are kept; more are refused.

### Added
- `parse_fa2_invoice` returns the line discount (`P_10`) as `discount_net`. It is empty when the line has none.

### Changed
- `generate_fa2_invoice` and `generate_fa3_invoice` refuse a line charge, which was ignored before. The schemas have no line field for it: include it in the unit price or invoice it as a separate line.

---

## [0.11.2] - 2026-12-30

### Fixed
- FA(2) and FA(3) invoice lines keep the decimals of the quantity (`P_8B`, up to 6) and the net unit price (`P_9A`, up to 8), as the official schemas allow. Both were rounded to 2 decimals, so a quantity of 1.255 was written as 1.26 and a unit price of 0.0125 as 0.01. Correction invoices were affected as well. Values with up to 2 decimals are written as before.
- FA(2) and FA(3) invoice lines take `unit_price_base_quantity` into account: `P_9A` is now the price of one unit. The base quantity was ignored, so a price of 125 per 100 units was written as 125 per unit instead of 1.25.

### Changed
- `generate_fa2_invoice` and `generate_fa3_invoice` refuse a quantity with more than 6 decimals or a unit price with more than 8, with an error that names the line and the field. Such values were rounded silently before; round them in the input to the precision you want on the invoice. The same applies when a price divided by its base quantity needs more than 8 decimals (for example 10 per 3 units), and a base quantity of zero or less is refused.

---

## [0.11.1] - 2026-12-08

### Security
- A confirmation token now only confirms the tool and the arguments it was issued for. Previously any unexpired token was accepted, so a token issued for one sign, submit or delete tool could execute another one, or the same one with different arguments. A mismatched call now returns `awaiting_confirmation` with a new token.

### Changed
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.39.0`.

---

## [0.11.0] - 2026-12-07

### Added
- KSeF administration tools (reviewed against the KSeF API 2.11.0 TEST build):
  - `get_ksef_token_limits` (`GET /tokens/limits`).
  - `create_ksef_internal_id`, `rename_ksef_internal_id`, `search_ksef_internal_ids` (`/internal-ids`).
  - `get_ksef_certificate_enrollment_data`, `request_ksef_certificate`, `get_ksef_certificate_enrollment_status`, `retrieve_ksef_certificates`, `search_ksef_certificates` (`/certificates/*`).
- Tools that change data at KSeF ask for confirmation and respect `KSEF_READ_ONLY`.
- `request_ksef_certificate` checks the context restriction carried in the CSR `OU` attribute (`nip-`, `internalid-`, `peppolid-`) before it asks for confirmation. KSeF enables the restriction on production from 2027-01-01.

### Changed
- KSeF error messages include the codes and descriptions from `exception.exceptionDetailList` (for example 25012 to 25016).
- Reference specifications refreshed: production OpenAPI (v2.10.1 build of 2026-12-02), TEST OpenAPI v2.11.0 and API changelog through v2.11.0. The endpoints used for invoice submission, status and search are unchanged since v2.9.0, and the FA(2) and FA(3) schemas are unchanged.
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.38.0` (per-request headers).

---

## [0.10.2] - 2026-11-17

### Fixed
- Interactive session open (`POST /sessions/online`) now sends `encryption.publicKeyId`, the identifier of the Ministry of Finance certificate used to wrap the session key (KSeF API v2.5.0 selector; 44 characters per the OpenAPI). Without it, a Ministry key rotation could make KSeF pick a different key than the one used for encryption. The value is read from the certificate selected for `SymmetricKeyEncryption` and omitted when KSeF does not return one or returns a malformed one.

### Changed
- Reference OpenAPI specification refreshed to KSeF API v2.9.0 (production 2026-10-15) and the API changelog added to the reference specs. Between v2.7.1 and v2.9.0 no other change affects the endpoints this package calls: v2.9.0 adds `OwnerPermissionScope` to a permissions query and documents error code `21001`; v2.8.x and v2.7.x concern collective identifiers, rate limits and documentation.

---

## [0.10.1] - 2026-09-12

### Changed
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.34.1` (was `>=1.34.0`). This package's own CI now runs `CHECK_PUBLIC_HYGIENE`, the pre-publish audit check that blocks accidental citations of the private orchestration repo.
- `generator.py`'s `_SYSTEM_INFO` version slot bumped to match (PL-SC-1).

---

## [0.8.6] - 2026-09-07

### Changed
- **regulatory-update: Peppol BIS 3.0 (PEF/B2G) spec pin 3.0.20 → 3.0.21, closes
  `regulatory-update` issue #11.** Same upstream release also flagged for
  `mcp-einvoicing-be`: released 2026-05-20, mandatory from 2026-08-17. New optional Profile 02
  "Billing with Response", UBL/CII 1.3.16, `PEPPOL-COMMON-R052`/`R053` raised to error, new
  Dutch-identifier rules — all inside the Peppol-specific Schematron overlay, which this package
  has never run (no `peppol/` business-rule validation exists here at all; `peppol/generator.py`,
  `parser.py`, `serializer.py` only delegate to core's UBL serializer/parser). Documentation-only
  pin refresh; no code change.

---

## [0.8.4] - 2026-08-31

### Fixed
- **PL-ERR-1:** `KSeFClient._request`'s KSeF-structured-error re-raise
  (`_raise_ksef_error`) was unreachable dead code — it only ran when
  `exc.response_body` was truthy, but `mcp-einvoicing-core`'s `PlatformError`
  never set that attribute, so every KSeF error surfaced as core's generic
  `HTTP error <code>` message instead of KSeF's own
  `{"exceptionCode": ..., "message": ...}` body. Fixed by
  `mcp-einvoicing-core` v1.28.0, which now threads the raw response body
  through `PlatformError.response_body`; the `hasattr` guard is removed
  since the attribute is now always present.
- **PL-TZ-1:** `_to_iso_datetime` passed a naive (offset-less) full datetime
  string straight through to `search_documents`'s `dateRange` filter. Such a
  value is assumed UTC and now gets `+00:00` appended; a value already
  carrying a `Z` suffix or an explicit offset is unaffected.

### Added
- `KSeFClient._request` now logs the KSeF API v2.6.0 `X-System-Warning`
  response header (additive, non-fatal) at `WARNING` level when present on
  an otherwise-successful response. Does not affect the return value.

Raises the core lower-bound pin to `>=1.28.0` (was `>=1.27.0`).

---

## [0.8.3] - 2026-08-31

### Fixed
- **PL-DISC-1:** the FA(2)/FA(3) XML generators inserted seller/buyer/line-item
  and note field values verbatim through `xml_escape()`, which only
  neutralizes the 5 XML metacharacters. KSeF API v2.4.0 (PRD-live since
  2026-07-16) rejects an otherwise schema-valid document containing a W3C
  XML 1.0 Appendix C "discouraged" code point (C1 controls + DEL, certain
  noncharacters) — a class of rejection the local XSD validator does not
  catch. `generator.py` now routes every text field through a new `_escape()`
  wrapper that applies `mcp_einvoicing_core.xml_utils.sanitize_xml_text()`
  (core v1.27.0) before escaping, rejecting generation with
  `DocumentGenerationError` rather than silently mutating a legally-binding
  invoice field. Added `tests/test_generator.py::TestDiscouragedCharacterSanitization`.
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.27.0` (was `>=1.20.0`)
  for `sanitize_xml_text`/`DiscouragedCharacterError`.

---

## [0.8.2] - 2026-08-24

### Fixed
- `FA2Parser.parse()` looked for a `<FaWiersze>` wrapper around `<FaWiersz>` rows that does not exist in the FA(2) schema, so `lines` was always empty for any real FA(2) XML, including this package's own generator output. Fixed to read `<FaWiersz>` as a direct child of `<Fa>`.
- `due_date` was reading `<P_6>` (date of supply/delivery/service completion), not the payment due date, which lives in `<Platnosc>/<TerminPlatnosci>/<Termin>` (same schema fact already applied to `FA2Generator` in the v0.8.1 `PL-PAY-1` fix). `<P_6>` is now parsed separately under `supply_date`.
- Added `tests/test_parser.py` — no test file previously existed for `FA2Parser`, which is how both bugs went unnoticed despite `parse_fa2_invoice` being a live registered MCP tool.

---

## [0.8.1] - 2026-08-24

### Fixed
- **PL-PAY-1:** FA(2) `<Platnosc>` (payment) block was structurally invalid. `_payment_block` emitted a non-existent invoice-level `<P_6>` element for `due_date` and an unwrapped `<RachunekBankowy>` spliced in before `<RodzajFaktury>`. `<P_6>` exists in the FA(2) schema but means "date of supply/service completion", not "payment due date" — it was also positioned wrong even on that reading. `due_date` and IBAN now emit inside a `<Platnosc>` block (`TerminPlatnosci`, `FormaPlatnosci`, `RachunekBankowy`), positioned as a sibling of `<FaWiersz>` after the invoice lines, mirroring `_fa3_platnosc_block`'s already-correct FA(3) shape. Not caught by v0.5.0's XSD-conformance tests because `sample_invoice` had no `due_date`/`payment_means`; added `tests/test_fa2_xsd_conformance.py` (payment-bearing FA(2) fixture, generate→XSD-validate) plus a structural unit test in `tests/test_generator.py`.

---

## [0.8.0] - 2026-08-24

### Changed
- **`peppol_send` now emits a real `wsse:Security` message signature.** `mcp-einvoicing-core` v1.20.0 fixed the AS4 transport client's `_apply_message_signature`, which previously computed a signature and discarded it, sending unsigned outbound messages. This is an API-compatible, wire-level behavior change — no code in this package changed to pick it up, but every outbound message sent through this package's `peppol_send` is now actually signed. **Not yet validated against a live sandbox Peppol AP**; treat as unverified at the transport level until that validation runs.
- Lower-bound pin on `mcp-einvoicing-core` raised to `>=1.20.0` (was `>=1.19.0`).

### Added
- New `xslt2` extra: `mcp-einvoicing-core[xslt2]>=1.20.0`. This package had no `[xslt2]` extra before — it is required by the new EUSR/TSR reporting and MLS tools below. `saxonche` also added to the `dev` extra so reporting/MLS tests run.
- Mounted three new opt-in core plugins in `server.py`, alongside the existing Peppol tool plugin:
  - `register_peppol_reporting_tools` (`mcp_einvoicing_core.peppol.reporting_tools`) — `validate_eusr_report`, `validate_tsr_report` (End User / Transaction Statistics Reports). Requires the `[xslt2]` extra.
  - `register_peppol_mls_tools` (`mcp_einvoicing_core.peppol.mls_tools`) — `validate_mls_message`, `build_mls_message` (Message Level Status). Requires the `[xslt2]` extra.
  - `register_en16931_codelist_tools` (`mcp_einvoicing_core.en16931_codelist_tools`) — 13 `list_*`/`check_*` pairs plus `get_en16931_codelist_version` for the EN 16931 semantic code lists. Requires `EINVOICING_EN16931_CODELIST_DIR` to be set to a local copy of the CEF Digital code lists (not bundled).
  - `peppol_directory_search` (public Peppol Directory search) arrives automatically via the existing `register_peppol_tools` mount — no `server.py` change needed for this one.
- All new tools are mounted unconditionally; they raise a clear error at call time (not at registration) when their extra or data directory is missing, matching the existing eDEC codelist tool pattern.

---

## [0.7.0] - 2026-08-22

### Added
- Initial changelog. Prior release history is recorded in the Git tags and
  GitHub Releases for this repository.
