"""FA(2) and FA(3) XML validators — XSD schema + KSeF business rules.

FA(2): XSD loaded from mcp_ksef_pl/schemas/schemat_FA(2)_v1-0E.xsd via importlib.resources.
FA(3): XSD loaded from mcp_ksef_pl/schemas/schemat_FA(3)_v1-0E.xsd via importlib.resources.

A document is valid only when every check has run: XML that cannot be parsed, or
a schema check that cannot run, gives an error.
"""

import atexit
import re
from contextlib import ExitStack
from decimal import Decimal, InvalidOperation
from importlib.resources import as_file, files
from typing import Any

from mcp_einvoicing_core import (
    BaseDocumentValidator,
    DocumentValidationResult,
    XSDValidationError,
)
from mcp_einvoicing_core.xml_utils import safe_fromstring, safe_parser, sanitize_xml_text

_FA2_NS = "http://crd.gov.pl/wzor/2023/06/29/12648/"
_FA3_NS = "http://crd.gov.pl/wzor/2025/06/25/13775/"

_FA2_SCHEMA_VERSION = "FA(2) v1-0E"
_FA3_SCHEMA_VERSION = "FA(3) v1-0E"

_SCHEMAS_PACKAGE = "mcp_ksef_pl.schemas"

# Keeps any temp-extracted resource (zip installs) alive for the process
# lifetime; as_file() is a no-op for normal directory installs.
_resource_stack = ExitStack()
atexit.register(_resource_stack.close)


def _resolve_schema_path(filename: str) -> str | None:
    """Resolve a bundled XSD to a real filesystem path via importlib.resources.

    Returns None if the resource is not present (e.g. package tampering).
    """
    resource = files(_SCHEMAS_PACKAGE).joinpath(filename)
    if not resource.is_file():
        return None
    real_path = _resource_stack.enter_context(as_file(resource))
    return str(real_path)


def _load_lxml() -> tuple[bool, object]:
    try:
        from lxml import etree  # type: ignore[import]

        return True, etree
    except ImportError:
        return False, None


def _xsd_validate(
    xml_content: str,
    schema_path: str | None,
    schema_version: str,
    errors: list[str],
    metadata: dict[str, object],
) -> Any:
    """Parse the document and run XSD validation.

    Returns the parsed root, or None when the document cannot be parsed. Every
    reason for not running the schema check is an error, so that a document is
    never reported valid without it.
    """
    metadata["xsd_validated"] = False
    has_lxml, etree = _load_lxml()
    if not has_lxml or etree is None:
        errors.append("XSD validation could not run: lxml is not installed.")
        return None
    try:
        root = safe_fromstring(xml_content.encode())
    except Exception as exc:
        errors.append(f"The XML cannot be parsed: {exc}")
        return None
    if not schema_path:
        errors.append(
            "XSD validation could not run: the bundled schema resource is missing. "
            "This indicates a packaging regression."
        )
        return root
    try:
        schema = etree.XMLSchema(etree.parse(schema_path, safe_parser()))
        if not schema.validate(root):
            xsd_error = XSDValidationError(
                errors=[str(e) for e in schema.error_log],
                schema_version=schema_version,
            )
            errors.append(str(xsd_error))
        metadata["xsd_validated"] = True
    except Exception as exc:
        errors.append(f"XSD validation could not run: {exc}")
    return root


def _check_transport_rules(xml_content: str, root: Any) -> list[str]:
    """Rules that KSeF applies on top of the schema (API changelog 2.3.0 and 2.4.0)."""
    errors: list[str] = []
    match = re.match(r"\ufeff?<\?xml\s[^>]*?encoding\s*=\s*[\"']([^\"']*)", xml_content)
    if match and match.group(1).upper() != "UTF-8":
        errors.append(f"KSeF accepts UTF-8 only; the prolog declares {match.group(1)!r}.")
    if root is None:
        return errors
    if root.getroottree().xpath("//processing-instruction()"):
        errors.append("KSeF refuses XML processing instructions.")
    from lxml import etree

    try:
        sanitize_xml_text(xml_content)
        sanitize_xml_text(etree.tostring(root, encoding="unicode"))
    except ValueError as exc:
        errors.append(f"KSeF refuses discouraged Unicode characters: {exc}")
    return errors


def _check_business_rules(
    root: Any,
    namespace: str,
    label: str,
    header: tuple[str, ...],
    required: tuple[tuple[str, str], ...],
) -> list[str]:
    """Check the parsed tree, so that any namespace prefix is accepted."""
    if root is None:
        return []
    if root.tag != f"{{{namespace}}}Faktura":
        return [f"Expected {label} namespace '{namespace}' not found."]
    ns = {"n": namespace}
    errors: list[str] = []
    for tag in header:
        if root.find(f"n:Naglowek/n:{tag}", ns) is None:
            errors.append(f"Missing mandatory header element: {tag}.")
    for path, message in required:
        if root.find("/".join(f"n:{part}" for part in path.split("/")), ns) is None:
            errors.append(message)
    date_element = root.find("n:Fa/n:P_1", ns)
    if date_element is not None and not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", (date_element.text or "").strip()
    ):
        errors.append("<P_1> must contain a date in YYYY-MM-DD format.")
    if root.find("n:Fa/n:FaWiersze", ns) is not None:
        errors.append(
            f"{label} must not use a <FaWiersze> wrapper; "
            "<FaWiersz> elements are direct children of <Fa>."
        )
    errors.extend(_check_total(root, ns))
    return errors


def _check_total(root: Any, ns: dict[str, str]) -> list[str]:
    """For a plain VAT invoice, P_15 is the sum of the P_13_x and P_14_x totals.

    A difference of up to 1.00 is accepted. The margin scheme (P_13_11) and every
    other invoice type are not checked.
    """
    fa = root.find("n:Fa", ns)
    if fa is None or fa.findtext("n:RodzajFaktury", "", ns).strip() != "VAT":
        return []
    if fa.find("n:P_13_11", ns) is not None:
        return []
    total = fa.findtext("n:P_15", None, ns)
    if total is None:
        return []
    try:
        parts = [
            Decimal((child.text or "").strip())
            for child in fa
            if isinstance(child.tag, str)
            and re.fullmatch(r"P_1[34]_\d+(_\d)?", child.tag.rpartition("}")[2])
        ]
        difference = Decimal(total.strip()) - sum(parts, Decimal("0"))
    except InvalidOperation:
        return []  # the schema check reports the malformed number
    if abs(difference) > 1:
        return [f"P_15 {total.strip()} differs from the sum of the P_13_x and P_14_x totals."]
    return []


_HEADER = ("KodFormularza", "WariantFormularza", "DataWytworzeniaFa")
_COMMON = (
    ("Podmiot1", "Missing seller block <Podmiot1>."),
    ("Podmiot2", "Missing buyer block <Podmiot2>."),
    ("Fa/P_1", "Missing invoice date <P_1>."),
    ("Fa/P_2", "Missing invoice number <P_2>."),
    ("Fa/P_15", "Missing gross total <P_15>."),
)


class FA2Validator(BaseDocumentValidator):
    """Validates KSeF FA(2) XML against XSD and business rules."""

    def get_schema_version(self) -> str:
        return _FA2_SCHEMA_VERSION

    def get_schema_path(self) -> str | None:
        return _resolve_schema_path("schemat_FA(2)_v1-0E.xsd")

    async def validate(self, xml_content: str) -> DocumentValidationResult:
        errors: list[str] = []
        metadata: dict[str, object] = {"schema_version": _FA2_SCHEMA_VERSION}
        root = _xsd_validate(
            xml_content, self.get_schema_path(), _FA2_SCHEMA_VERSION, errors, metadata
        )
        required = (*_COMMON, ("Fa/FaWiersz", "Missing invoice lines <FaWiersz>."))
        errors.extend(_check_business_rules(root, _FA2_NS, "FA(2)", _HEADER, required))
        return DocumentValidationResult(
            valid=len(errors) == 0, errors=errors, warnings=[], metadata=metadata
        )


class FA3Validator(BaseDocumentValidator):
    """Validates KSeF FA(3) XML against XSD and business rules (PL-6.2)."""

    def get_schema_version(self) -> str:
        return _FA3_SCHEMA_VERSION

    def get_schema_path(self) -> str | None:
        return _resolve_schema_path("schemat_FA(3)_v1-0E.xsd")

    async def validate(self, xml_content: str) -> DocumentValidationResult:
        errors: list[str] = []
        metadata: dict[str, object] = {"schema_version": _FA3_SCHEMA_VERSION}
        root = _xsd_validate(
            xml_content, self.get_schema_path(), _FA3_SCHEMA_VERSION, errors, metadata
        )
        errors.extend(_check_transport_rules(xml_content, root))
        required = (
            *_COMMON,
            ("Podmiot2/JST", "Missing mandatory FA(3) buyer flag <JST>."),
            ("Podmiot2/GV", "Missing mandatory FA(3) buyer flag <GV>."),
            ("Fa/RodzajFaktury", "Missing mandatory FA(3) element <RodzajFaktury>."),
            ("Fa/Adnotacje", "Missing mandatory FA(3) element <Adnotacje>."),
        )
        errors.extend(_check_business_rules(root, _FA3_NS, "FA(3)", _HEADER, required))
        return DocumentValidationResult(
            valid=len(errors) == 0, errors=errors, warnings=[], metadata=metadata
        )
