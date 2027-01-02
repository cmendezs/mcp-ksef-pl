# Tool reference — `mcp_ksef_pl`

This file is generated from the MCP server's tool registry by `scripts/gen_tool_reference.py`. Do not edit it by hand; run the script instead.

**Tools:** 66

## `build_mls_message`

Build a document-level MLS response and return it base64-encoded.

For per-line responses, build the document directly with
`mcp_einvoicing_core.peppol.mls.build_mls`.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `mls_id` | string | yes |  | The ``cbc:ID`` of this MLS document. |
| `issue_date` | string | yes |  | ISO date string, e.g. "2026-08-23". |
| `sender_scheme_id` | string | yes |  | ICD scheme of the sending Access Point's endpoint. |
| `sender_value` | string | yes |  | Sending Access Point's endpoint value. |
| `receiver_scheme_id` | string | yes |  | ICD scheme of the receiving endpoint (normally the original message's SBDH ``MLS_TO`` scheme). |
| `receiver_value` | string | yes |  | Receiving endpoint value. |
| `document_reference_id` | string | yes |  | The SBDH ``InstanceIdentifier`` of the source message this MLS reports on. |
| `response_code` | string | yes |  | "AB" (Acknowledged), "AP" (Accepted), or "RE" (Rejected). |
| `issue_time` | string | no | `''` | Optional ISO time string, e.g. "12:00:00Z". |
| `description` | string | no | `''` | Optional human-readable response text. |
| `status_reason_code` | string | no | `''` | Optional: "SV", "BV", "BW", or "FD" (required by the Schematron when response_code is "RE"). |

## `check_allowance_reason_code`

Check whether *code* is a recognized allowance reason code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_charge_reason_code`

Check whether *code* is a recognized charge reason code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_country_code`

Check whether *code* is a recognized ISO 3166-1 alpha-2 country code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_currency_code`

Check whether *code* is a recognized ISO 4217 currency code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_document_name_code`

Check whether *code* is a recognized UNCL1001 document name code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_document_type_id_in_codelist`

Check whether a (scheme, value) pair is a recognized Peppol document type identifier.

Requires EINVOICING_PEPPOL_CODELIST_DIR (see `list_participant_id_schemes`).
Searches all entries regardless of state, so a historical (deprecated
or removed) document type is still reported as found.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `scheme` | string | yes |  |  |
| `value` | string | yes |  |  |

## `check_eas_code`

Check whether *code* is a recognized Electronic Address Scheme code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_icd_code`

Check whether *code* is a recognized ISO 6523 ICD code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_item_type_code`

Check whether *code* is a recognized item type identification code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_mime_code`

Check whether *code* is a recognized MIME type for embedded attachments.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_participant_id_scheme_in_codelist`

Check whether a 4-digit ISO 6523 ICD code (e.g. "0208") is a recognized Peppol scheme.

Requires EINVOICING_PEPPOL_CODELIST_DIR (see `list_participant_id_schemes`).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `icd` | string | yes |  |  |

## `check_payment_means_code`

Check whether *code* is a recognized UNCL4461 payment means code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_process_id_in_codelist`

Check whether a (scheme, value) pair is a recognized Peppol process identifier.

Requires EINVOICING_PEPPOL_CODELIST_DIR (see `list_participant_id_schemes`).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `scheme` | string | yes |  |  |
| `value` | string | yes |  |  |

## `check_reference_qualifier_code`

Check whether *code* is a recognized UNCL1153 reference qualifier code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_vat_category_code`

Check whether *code* is a recognized UNCL5305 VAT category code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `check_vatex_code`

Check whether *code* is a recognized VATEX VAT exemption reason code.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `code` | string | yes |  |  |

## `create_ksef_internal_id`

Create an internal unit identifier (InternalId) in the NIP context.

CHANGES DATA AT THE TAX AUTHORITY. HUMAN-IN-THE-LOOP: call without
confirmation_token first, show the summary to the user, then call again with it.
Requires the Owner or SubunitManage permission.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `internal_id` | string | yes |  |  |
| `name` | string | yes |  |  |
| `session_token` | string | no | `''` |  |
| `confirmation_token` | string | no | `''` |  |

## `generate_fa2_invoice`

Generate a KSeF-compliant FA(2) XML invoice from structured invoice data.

Returns the FA(2) XML string ready for submission to KSeF.
The seller's nip must be a Polish NIP (10 digits).

Line quantities may have up to 6 decimals and unit prices up to 8 (KSeF
schema limits). Values with more decimals are refused, not rounded.
A price given per unit_price_base_quantity units is converted to the
price of one unit.
Line allowances are written as the line discount (P_10); line_net_amount
must already be reduced by them. Line charges are refused, because the
schema has no field for them. Document-level allowances and charges are
refused for the same reason: spread an allowance over the lines, and
invoice a charge as a separate line.

VAT categories: S (23, 8 or 5%), Z (0% domestic), K (0% intra-EU supply of
goods), G (0% export), E (exempt), O (outside the scope of Polish VAT) and
AE (reverse charge: domestic when the buyer has a NIP, services to another
EU country when the buyer has an EU VAT number instead). For E, give the
legal basis in exemption_reason of the tax line, and its kind in
exemption_legal_basis.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `invoice` | object | yes |  | EN 16931 invoice extended for KSeF FA(2)/FA(3) submission.  National extensions:   numer_ksef  — KSeF reference number, assigned by the platform post-clearance.                 Not present on the outbound document; populated from the                 clearance response and stored here for tracking.   exemption_legal_basis: kind of legal basis stated for exempt sales.  The _allowed_profiles class variable is left as None because KSeF does not use EN 16931 GuidelineID URNs. The profile field should be set to the KSeF schema identifier or left to the generating tool's convention. |

## `generate_fa3_invoice`

Generate a KSeF-compliant FA(3) XML invoice from structured invoice data.

FA(3) is required for all new invoice submissions via KSeF API v2.
Use this tool, not generate_fa2_invoice, before calling submit_invoice_to_ksef.

The seller's nip must be a Polish NIP (10 digits).
The buyer is identified by nip, by eu_vat_country/eu_vat_id or by vat_id;
<BrakID> is written only when none of them is given. City and postcode go into
the second address line.

tax_lines are required and must agree with the lines and the totals.
Refused, not dropped: prepaid and rounding amounts, an amount_due that differs
from the total, advance and settlement invoices, and a taxed foreign currency
invoice without the VAT in PLN (one taxed rate, vat_accounting_currency_code
'PLN' and tax_total_in_accounting_currency). A credit note (type 381) needs
rodzaj_faktury='KOR', a correction reference and negative amounts.
delivery_date (P_6) or the billing period (OkresFa) is written.

Annotations: cash_accounting, self_billing (or type 389),
triangular_simplified and split_payment. split_payment must be set for a taxed
invoice above PLN 15,000 or in a foreign currency.

Line quantities may have up to 6 decimals and unit prices up to 8 (KSeF
schema limits). Values with more decimals are refused, not rounded.
A price given per unit_price_base_quantity units is converted to the
price of one unit.
Line allowances are written as the line discount (P_10); line_net_amount
must already be reduced by them. Line charges are refused, because the
schema has no field for them. Document-level allowances and charges are
refused for the same reason: spread an allowance over the lines, and
invoice a charge as a separate line.

VAT categories: S (23, 8 or 5%), Z (0% domestic), K (0% intra-EU supply of
goods), G (0% export), E (exempt), O (outside the scope of Polish VAT) and
AE (reverse charge: domestic when the buyer has a NIP, services to another
EU country when the buyer has an EU VAT number instead). For E, give the
legal basis in exemption_reason of the tax line, and its kind in
exemption_legal_basis.

Use the optional `options` parameter to supply:
  - IPKSeF / LinkDoPlatnosci payment identifiers (PL-2.2)
  - Correction invoice reference (rodzaj_faktury=KOR + correction block) (PL-4.1)
  - Supporting document attachments (<Zalacznik>) (PL-2.3)
  - Third parties (<Podmiot3>), and the buyer_jst / buyer_vat_group flags
  - Enforcement authority, bailiff or tax representative (<PodmiotUpowazniony>)

Returns the FA(3) XML string ready for submit_invoice_to_ksef.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `invoice` | object | yes |  | EN 16931 invoice extended for KSeF FA(2)/FA(3) submission.  National extensions:   numer_ksef  — KSeF reference number, assigned by the platform post-clearance.                 Not present on the outbound document; populated from the                 clearance response and stored here for tracking.   exemption_legal_basis: kind of legal basis stated for exempt sales.  The _allowed_profiles class variable is left as None because KSeF does not use EN 16931 GuidelineID URNs. The profile field should be set to the KSeF schema identifier or left to the generating tool's convention. |
| `options` | object | null | no | `None` |  |

## `generate_peppol_invoice`

Generate a Peppol BIS Billing 3.0 / EN 16931 UBL 2.1 XML invoice.

Use this for cross-border B2B invoicing via the Peppol network.
For domestic Polish invoicing, use generate_fa3_invoice instead.
Seller and buyer need a postal address.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `invoice` | object | yes |  | EN 16931 invoice extended for KSeF FA(2)/FA(3) submission.  National extensions:   numer_ksef  — KSeF reference number, assigned by the platform post-clearance.                 Not present on the outbound document; populated from the                 clearance response and stored here for tracking.   exemption_legal_basis: kind of legal basis stated for exempt sales.  The _allowed_profiles class variable is left as None because KSeF does not use EN 16931 GuidelineID URNs. The profile field should be set to the KSeF schema identifier or left to the generating tool's convention. |

## `get_en16931_codelist_version`

Report the CEF EN 16931 code-list release version(s) currently configured locally.

_No parameters._

## `get_ksef_certificate_enrollment_data`

Get the identification data that a KSeF certificate request (CSR) must contain.

Use the returned DN attributes unchanged. The AccessToken must come from a signature
(XAdES) authentication; a KSeF system token is refused.
context_identifier_type is "Nip", "InternalId" or "PeppolId".

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `context_identifier_type` | string | null | no | `None` |  |
| `context_identifier_value` | string | no | `''` |  |
| `session_token` | string | no | `''` |  |

## `get_ksef_certificate_enrollment_status`

Get the status of a KSeF certificate request.

When issued, the result carries 'certificateSerialNumber'.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `reference_number` | string | yes |  |  |
| `session_token` | string | no | `''` |  |

## `get_ksef_invoice_status`

Retrieve the processing status of a submitted KSeF invoice (API v2).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `reference_number` | string | yes |  | ("{sessionRef}:{invoiceRef}").  Pass just the sessionRef               to retrieve the overall session status instead. |

## `get_ksef_token_limits`

Get the KSeF token limit of the current context and how many tokens can still be created.

Requires the CredentialsManage or CredentialsRead permission.

Returns {'limit': int, 'remaining': int}.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `session_token` | string | no | `''` |  |

## `get_peppol_codelist_version`

Report the OpenPeppol eDEC code list release version(s) currently configured locally.

_No parameters._

## `list_allowance_reason_codes`

List allowance reason codes from the CEF EN 16931 code list.

_No parameters._

## `list_charge_reason_codes`

List charge reason codes from the CEF EN 16931 code list.

_No parameters._

## `list_country_codes`

List ISO 3166-1 alpha-2 country codes from the CEF EN 16931 code list.

_No parameters._

## `list_currency_codes`

List ISO 4217 currency codes from the CEF EN 16931 code list.

_No parameters._

## `list_document_name_codes`

List UNCL1001 document name codes from the CEF EN 16931 code list.

_No parameters._

## `list_document_type_ids`

List Peppol document type identifiers from the OpenPeppol eDEC code list.

Requires EINVOICING_PEPPOL_CODELIST_DIR (see `list_participant_id_schemes`).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `active_only` | boolean | no | `True` | When True (default), omit deprecated/removed entries. |

## `list_eas_codes`

List Electronic Address Scheme (EAS) codes from the CEF EN 16931 code list.

_No parameters._

## `list_icd_codes`

List ISO 6523 ICD codes from the CEF EN 16931 code list.

_No parameters._

## `list_item_type_codes`

List item type identification codes from the CEF EN 16931 code list.

_No parameters._

## `list_mime_codes`

List recognized MIME types for embedded attachments.

_No parameters._

## `list_participant_id_schemes`

List Peppol participant identifier (ICD) schemes from the OpenPeppol eDEC code list.

Requires EINVOICING_PEPPOL_CODELIST_DIR to point at a local copy of
the eDEC "Participant Identifier Schemes" GeneriCode export (not
bundled with this package, no confirmed redistribution rights, see
`mcp_einvoicing_core.peppol.codelists` module docstring).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `active_only` | boolean | no | `True` | When True (default), omit deprecated/removed entries. |

## `list_payment_means_codes`

List UNCL4461 payment means codes from the CEF EN 16931 code list.

_No parameters._

## `list_process_ids`

List Peppol process identifiers from the OpenPeppol eDEC code list.

Requires EINVOICING_PEPPOL_CODELIST_DIR (see `list_participant_id_schemes`).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `active_only` | boolean | no | `True` | When True (default), omit deprecated/removed entries. |

## `list_reference_qualifier_codes`

List UNCL1153 reference qualifier codes from the CEF EN 16931 code list.

_No parameters._

## `list_spis_use_case_ids`

List Peppol SPIS use case identifiers from the OpenPeppol eDEC code list.

Requires EINVOICING_PEPPOL_CODELIST_DIR (see `list_participant_id_schemes`).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `active_only` | boolean | no | `True` | When True (default), omit deprecated/removed entries. |

## `list_vat_category_codes`

List UNCL5305 VAT category codes from the CEF EN 16931 code list.

_No parameters._

## `list_vatex_codes`

List VATEX (VAT exemption reason) codes from the CEF EN 16931 code list.

_No parameters._

## `parse_fa2_invoice`

Parse a KSeF FA(2) XML invoice into a structured dictionary.

Returns a nested dict with 'header', 'seller', 'buyer', 'invoice', and 'lines' keys.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_content` | string | yes |  |  |

## `parse_fa3_invoice`

Parse a KSeF FA(3) XML invoice into a structured dictionary.

Returns a nested dict with 'header', 'seller', 'buyer', 'invoice', and 'lines'
keys. Only the fields named in the result are read: correction data, annexes,
third parties and payment details are not returned.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_content` | string | yes |  |  |

## `peppol_directory_search`

Search the Peppol Directory for registered participants.

Public, unauthenticated search (no relation to SMP lookup). At least
one of q/participant/name/country/doctype must be supplied.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `q` | string | null | no | `None` | General purpose query term, matched across all fields. |
| `participant` | string | null | no | `None` | Exact match on a scheme-qualified participant ID (e.g. "iso6523-actorid-upis::0208:0123456789"). |
| `name` | string | null | no | `None` | Partial match on business entity name (min. 3 characters). |
| `country` | string | null | no | `None` | Exact match on ISO 3166-2 country code. |
| `doctype` | string | null | no | `None` | Exact match on a full document type identifier URN. |
| `result_page_index` | integer | no | `0` | 0-based result page index. |
| `result_page_count` | integer | no | `20` | Results per page. |
| `environment` | string | no | `'production'` | "production" or "test". |

## `peppol_get_service_endpoint`

Fetch the AS4 endpoint for a Peppol participant's document type.

Resolves the SMP hostname via DNS, then fetches service metadata for
*document_type_id*. If the SMP returns a redirect, the result's
`redirect_url` is set and `endpoint_url` is None; callers must not
follow more than one redirect hop (SMP 1.4.0 §3.2).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `identifier` | string | yes |  | Peppol participant ID or adaptable national identifier. |
| `document_type_id` | string | no | `'urn:oasis:names:specification:ubl:schema:xsd:Invoice-2::Invoice##urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0::2.1'` | Peppol document type identifier URN (default: BIS Billing 3.0 invoice). |
| `environment` | string | no | `'production'` | "production" or "test". |

## `peppol_lookup_participant`

Check whether a business is registered on the Peppol network.

Performs a DNS-over-HTTPS U-NAPTR lookup followed by an SMP
service-group request to determine registration status and the list
of supported document type identifiers.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `identifier` | string | yes |  | Peppol participant ID ("<scheme>:<value>") or a bare national identifier this server knows how to adapt (e.g. a VAT number, if a national identifier adapter is configured). |
| `environment` | string | no | `'production'` | "production" or "test". |

## `peppol_send`

Send a UBL/CII invoice to a Peppol participant via AS4.

Looks up the recipient's AS4 endpoint (SMP), builds the ebMS3/AS4
envelope, and transmits it using the supplied signing credentials.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `invoice_xml_base64` | string | yes |  | Base64-encoded UBL or CII invoice XML. |
| `recipient_identifier` | string | yes |  | Peppol participant ID or adaptable national identifier of the receiver. |
| `sender_id` | string | yes |  | Peppol AP identifier of the sender. |
| `certificate_path` | string | yes |  | Path to the PEM-encoded signing certificate. |
| `private_key_path` | string | yes |  | Path to the PEM-encoded private key. |
| `private_key_password` | string | no | `''` | Optional password for the private key. |
| `document_type_id` | string | no | `'urn:oasis:names:specification:ubl:schema:xsd:Invoice-2::Invoice##urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0::2.1'` | Peppol document type identifier URN (default: BIS Billing 3.0 invoice). |
| `environment` | string | no | `'test'` | "production" or "test". |

## `rename_ksef_internal_id`

Rename the unit behind an internal identifier (InternalId).

CHANGES DATA AT THE TAX AUTHORITY. HUMAN-IN-THE-LOOP: call without
confirmation_token first, show the summary to the user, then call again with it.
Requires the Owner or SubunitManage permission.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `internal_id` | string | yes |  |  |
| `name` | string | yes |  |  |
| `session_token` | string | no | `''` |  |
| `confirmation_token` | string | no | `''` |  |

## `request_ksef_certificate`

Submit a KSeF certificate request. The caller builds and signs the CSR.

CHANGES DATA AT THE TAX AUTHORITY. HUMAN-IN-THE-LOOP: call without
confirmation_token first, show the summary to the user, then call again with it.
Never pass a private key to this tool.

To restrict the certificate to one context, add a single organizationalUnitName (OU)
attribute to the CSR: "nip-<NIP>", "internalid-<internal id>" or "peppolid-<id>".
Without OU the certificate is unrestricted. The restriction is available on
production from 2027-01-01.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `certificate_name` | string | yes |  |  |
| `certificate_type` | string | yes |  |  |
| `csr` | string | yes |  |  |
| `valid_from` | string | null | no | `None` |  |
| `session_token` | string | no | `''` |  |
| `confirmation_token` | string | no | `''` |  |

## `resolve_peppol_dns`

Resolve the SMP hostname for a Peppol participant via DNS only.

Performs the raw U-NAPTR (SML) lookup without fetching the SMP
service group, useful for diagnosing whether a participant is
registered in the SML independently of SMP reachability.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `identifier` | string | yes |  | Peppol participant ID or adaptable national identifier. |
| `environment` | string | no | `'production'` | "production" or "test". |

## `retrieve_ksef_certificates`

Download issued KSeF certificates (1 to 10 serial numbers, Base64 DER).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `certificate_serial_numbers` | array[string] | yes |  |  |
| `session_token` | string | no | `''` |  |

## `search_ksef_certificates`

List KSeF certificates of the authenticated subject, optionally filtered.

A restricted certificate is returned with a 'contextIdentifier'. page_size is 10 to 50.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `certificate_serial_number` | string | null | no | `None` |  |
| `name` | string | null | no | `None` |  |
| `certificate_type` | string | null | no | `None` |  |
| `status` | string | null | no | `None` |  |
| `expires_after` | string | null | no | `None` |  |
| `context_identifier_type` | string | null | no | `None` |  |
| `context_identifier_value` | string | null | no | `None` |  |
| `page_size` | integer | no | `10` |  |
| `page_offset` | integer | no | `0` |  |
| `session_token` | string | no | `''` |  |

## `search_ksef_internal_ids`

List internal unit identifiers of the NIP context, optionally filtered.

page_size is 10 to 100. When the result has a non-empty 'continuationToken', pass it
as continuation_token to read the next page. Requires the Owner or SubunitManage
permission.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `internal_id` | string | null | no | `None` |  |
| `name` | string | null | no | `None` |  |
| `page_size` | integer | no | `10` |  |
| `continuation_token` | string | no | `''` |  |
| `session_token` | string | no | `''` |  |

## `search_ksef_invoices`

Query invoices stored in KSeF for a date range.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `date_from` | string | yes |  |  |
| `date_to` | string | yes |  |  |
| `subject_type` | string | no | `'Subject1'` | or 'SubjectAuthorized' (authorised representative). Case-insensitive;           normalized to the KSeF v2 PascalCase enum before submission. |
| `page_offset` | integer | no | `0` | of the previous result to continue. |

## `submit_invoice_to_ksef`

Submit a FA(3) XML invoice to the KSeF platform (API v2).

KSeF API v2 requires FA(3) format for submission.  Use generate_fa3_invoice
to produce FA(3) XML before calling this tool.

HUMAN-IN-THE-LOOP: Call without confirmation_token first to receive a
confirmation summary and token.  Show the summary to the user, then call
again with confirmation_token set to execute the actual submission.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_content` | string | yes |  |  |
| `session_token` | string | no | `''` | Obtain via the challenge → authenticate → redeem flow:                       https://github.com/CIRFMF/ksef-docs/blob/main/uwierzytelnianie.md |
| `session_token_expires_at` | string | no | `''` | A warning is logged if fewer than 60 seconds remain;                       submission is blocked if the token is already expired. |
| `confirmation_token` | string | no | `''` |  |

## `validate_eusr_report`

Validate a Peppol End User Statistics Report (EUSR) document.

Runs XSD structural validation, then Schematron business rules
(requires the ``[xslt2]`` optional extra).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `report_xml_base64` | string | yes |  | Base64-encoded EUSR XML document. |

## `validate_fa2_invoice`

Validate a KSeF FA(2) XML invoice.

Runs XSD validation and Polish business-rule checks. A document that cannot be
parsed, or a schema check that cannot run, gives valid=false.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_content` | string | yes |  |  |

## `validate_fa3_invoice`

Validate a KSeF FA(3) XML invoice before submission to KSeF API v2 (PL-6.2).

Runs XSD validation against the bundled FA(3) schema, the KSeF rules on the
encoding, processing instructions and discouraged characters, and
business-rule checks (namespace, mandatory elements, JST/GV flags, P_15
against the VAT totals of a VAT invoice). A document that cannot be parsed,
or a schema check that cannot run, gives valid=false.

Call this after generate_fa3_invoice and before submit_invoice_to_ksef.
Returns a DocumentValidationResult with errors and warnings.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_content` | string | yes |  |  |

## `validate_mls_message`

Validate a Peppol Message Level Status (MLS) document.

Runs the bundled MLS Schematron rules (requires the ``[xslt2]``
optional extra). No bespoke MLS XSD exists — full UBL 2.1 XSD
validation is out of scope.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `mls_xml_base64` | string | yes |  | Base64-encoded MLS (UBL ApplicationResponse-2) XML. |

## `validate_peppol_invoice`

Validate a Peppol BIS 3.0 / EN 16931 UBL 2.1 XML invoice.

Checks the CEN EN16931 base rules only (structural + arithmetic/totals,
~50 BR-* rules) via mcp-einvoicing-core's bundled Schematron validator.
Does NOT check the Peppol-specific overlay (profile/process ID
registration, EndpointID scheme, narrowed code lists) — the result's
metadata.scope is "en16931-base-only", and a warning is included. This is
not a full Peppol BIS3 conformance check; a document that passes may
still be rejected by a real Peppol Access Point (no confirmed
OpenPeppol redistribution rights for the overlay rules).

Call this after generate_peppol_invoice to check the generated output.
Returns a DocumentValidationResult with errors and warnings.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_content` | string | yes |  |  |

## `validate_polish_nip`

Validate a Polish NIP (tax identification number).

Applies the official 10-digit checksum algorithm.
Accepts NIP with or without dashes/spaces.

Returns {'valid': bool, 'nip': str, 'normalized': str}.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `nip` | string | yes |  |  |

## `validate_polish_regon`

Validate a Polish REGON (business registry number — 9 or 14 digits).

Returns {'valid': bool, 'regon': str, 'length': int}.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `regon` | string | yes |  |  |

## `validate_tsr_report`

Validate a Peppol Transaction Statistics Report (TSR) document.

Runs XSD structural validation, then Schematron business rules
(requires the ``[xslt2]`` optional extra).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `report_xml_base64` | string | yes |  | Base64-encoded TSR XML document. |
