"""Every use case asks who is calling before it does anything.

Checked on the source rather than by calling thirty methods with invented
arguments: the first statement of each public coroutine must be the check, and
a new method without one fails here. Two behavioural tests prove the check does
what it says.
"""

from __future__ import annotations

import ast
import inspect
import textwrap

import pytest

from ea.domain.archimate import ElementType as E
from ea.domain.errors import NotAuthenticatedError, NotAuthorisedError
from ea.domain.ports import ElementFilter
from ea.services.analysis import AnalysisService
from ea.services.architecture import ArchitectureService
from ea.services.audit import AuditService
from ea.services.baselines import BaselineService
from ea.services.caller import acting_as
from ea.services.change_requests import ChangeRequestService
from ea.services.compliance import ComplianceService
from ea.services.diagrams import DiagramService
from ea.services.documents import DocumentService
from ea.services.engagements import EngagementService
from ea.services.exchanges import ExchangeService
from ea.services.external import ExternalReferenceService
from ea.services.files import FileService
from ea.services.ipam import IpamService
from ea.services.packages import PackageService
from ea.services.profiles import ProfileService
from ea.services.reports import ReportService
from ea.services.requirements import RequirementService
from ea.services.saved_queries import SavedQueryService
from ea.services.templates import TemplateService
from ea.services.timeline import TimelineService
from ea.services.togaf import TogafService
from tests.conftest import a_reader

WRITES = {
    AnalysisService: set(),
    AuditService: set(),
    BaselineService: {"create", "delete", "restore"},
    ArchitectureService: {
        "create_element",
        "update_element",
        "complete_element",
        "delete_element",
        "connect",
        "update_relationship",
        "disconnect",
    },
    DiagramService: {
        "create",
        "update",
        "delete",
        "replace_layout",
        "generate",
        "freeze",
        "unfreeze",
    },
    ProfileService: {
        "create_profile",
        "update_profile",
        "delete_profile",
        "add_stereotype",
        "replace_stereotype",
        "delete_stereotype",
        "import_profile",
        "apply_stereotypes",
        "apply_stereotype",
        "remove_stereotype",
    },
    TogafService: {"bootstrap"},
    TemplateService: {
        "create_template",
        "update_template",
        "delete_template",
        "create_from_diagram",
        "instantiate",
    },
    EngagementService: {
        "create",
        "update",
        "delete",
        "transition",
        "govern",
        "advance_phase",
        "approve_phase",
        "set_members",
        "link_deliverable",
        "ready_to_link",
        "waive_deliverable",
        "unlink_deliverable",
    },
    ComplianceService: {
        "create_review",
        "update_review",
        "record_assessments",
        "move_review",
        "decide_review",
        "delete_review",
        "request_dispensation",
        "decide_dispensation",
    },
    ChangeRequestService: {"submit", "assess", "decide", "close"},
    DocumentService: {"attach", "attach_text", "revise", "revise_text", "discard", "reindex_all"},
    ExchangeService: {"import_exchange"},
    ExternalReferenceService: {"link", "refresh", "refresh_element", "unlink", "open_issue"},
    FileService: {"upload", "delete", "set_details", "reconcile"},
    PackageService: {"create", "update", "delete", "move_elements"},
    RequirementService: set(),
    ReportService: {"deposit"},
    SavedQueryService: {"create", "update", "delete"},
    TimelineService: {"create_gap"},
    IpamService: {"declare_network", "assign_address", "allocate_next", "release_address"},
}


APPROVALS = {
    PackageService: {"publish", "reopen"},
    EngagementService: {"govern", "approve_phase"},  # docs/adr/0083
    # The decisions of governance (docs/adr/0086, 0087): never an editor's, never an agent's.
    ComplianceService: {"decide_review", "decide_dispensation"},
    ChangeRequestService: {"decide"},
}  # the approver's gestures (docs/adr/0048)


def first_call(method: object) -> str | None:
    """The name called by the first statement, whether or not it is kept.

    `require_editor()` and `caller = require_editor()` are the same check; the
    second is what a use case writes when it needs the caller it just proved —
    `FileService.upload` records who uploaded a file. Refusing the assignment
    would push that lookup somewhere else and make the rule weaker, not
    stricter: what matters is that nothing runs before the check.
    """
    tree = ast.parse(textwrap.dedent(inspect.getsource(method)))  # type: ignore[arg-type]
    body = tree.body[0].body  # type: ignore[attr-defined]
    statements = [
        s for s in body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
    ]
    if not statements:
        return None
    first = statements[0]
    called = first.value if isinstance(first, ast.Expr | ast.Assign | ast.AnnAssign) else None
    if isinstance(called, ast.Call):
        func = called.func
        return func.id if isinstance(func, ast.Name) else None
    return None


def public_coroutines(service: type) -> list[str]:
    return [
        name
        for name, member in vars(service).items()
        if not name.startswith("_") and inspect.iscoroutinefunction(member)
    ]


@pytest.mark.parametrize("service", list(WRITES), ids=lambda s: s.__name__)
def test_every_public_use_case_starts_by_checking_its_caller(service: type) -> None:
    for name in public_coroutines(service):
        expected = (
            "require_approver"
            if name in APPROVALS.get(service, set())
            else "require_editor"
            if name in WRITES[service]
            else "require_caller"
        )
        assert first_call(getattr(service, name)) == expected, f"{service.__name__}.{name}"


@pytest.mark.parametrize("service", list(WRITES), ids=lambda s: s.__name__)
def test_the_write_list_names_only_methods_that_exist(service: type) -> None:
    assert WRITES[service] <= set(public_coroutines(service))


@pytest.mark.asyncio
async def test_nobody_reads_nothing(service: ArchitectureService, nobody_calling: None) -> None:
    with pytest.raises(NotAuthenticatedError):
        await service.list_elements(ElementFilter())


@pytest.mark.asyncio
async def test_a_reader_cannot_create(service: ArchitectureService) -> None:
    with acting_as(a_reader()), pytest.raises(NotAuthorisedError):
        await service.create_element(element_type=E.APPLICATION_COMPONENT, name="Billing")


@pytest.mark.asyncio
async def test_a_reader_cannot_create_a_diagram(diagram_service: DiagramService) -> None:
    with acting_as(a_reader()), pytest.raises(NotAuthorisedError):
        await diagram_service.create(name="Vente")


@pytest.mark.asyncio
async def test_a_reader_opens_the_diagram_list(diagram_service: DiagramService) -> None:
    with acting_as(a_reader()):
        assert await diagram_service.list_diagrams() == ()
