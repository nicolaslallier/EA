"""The library of built-in report templates: the general ones and the TOGAF deliverables.

Templates are code (docs/adr/0062): this module only gathers them under their id, so the
service and both adapters list the same ones in the same order (docs/adr/0088).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from ea.domain.errors import UnknownReportTemplateError
from ea.domain.reports import DIAGRAM_SHEET, PACKAGE_INVENTORY, ReportTemplate
from ea.domain.togaf_reports import TOGAF_TEMPLATES

BUILT_IN_TEMPLATES: Final[Mapping[str, ReportTemplate]] = MappingProxyType(
    {template.id: template for template in (DIAGRAM_SHEET, PACKAGE_INVENTORY, *TOGAF_TEMPLATES)}
)


def template_by_id(template_id: str) -> ReportTemplate:
    try:
        return BUILT_IN_TEMPLATES[template_id]
    except KeyError:
        msg = f"no report template {template_id!r}; GET /report-templates lists them"
        raise UnknownReportTemplateError(msg) from None
