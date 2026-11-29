"""Request and response models for the architecture endpoints.

Requests forbid unknown fields, so a typo in a client is a 422 and not a
silently ignored attribute. Responses are built explicitly from the domain
entities rather than serialised from them, so nothing internal can leak into a
payload by being added to a dataclass.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, datetime
from itertools import islice
from typing import Annotated, Any, Final, Literal, Self, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, Strict, model_validator

from ea.domain.adm import (
    EVIDENCE_TYPES,
    EXPECTATIONS,
    MAX_ENGAGEMENT_DESCRIPTION,
    MAX_ENGAGEMENT_MEMBERS,
    MAX_ENGAGEMENT_NAME,
    MAX_PHASE_NOTE,
    MAX_WAIVER_REASON,
    MEMBER_TYPES,
    PHASE_ORDER,
    Deliverable,
    DeliverableAction,
    DeliverableKind,
    DeliverableSource,
    DeliverableState,
    EngagementAction,
    EngagementStatus,
    EngagementSummary,
    MemberRole,
    Minimum,
    Phase,
    PhaseAction,
    PhaseRow,
    PhaseRun,
    PhaseState,
    RunState,
    deliverable_state,
)
from ea.domain.analytics import DIMENSION_PATTERN, MAX_BUCKETS, Aggregate, Metric
from ea.domain.approval import ApprovalState, Transition, allowed_transitions
from ea.domain.archimate import (
    AccessType,
    Aspect,
    ElementType,
    Layer,
    RelationshipCategory,
    RelationshipType,
    Viewpoint,
    ViewpointCategory,
    ViewpointId,
    permitted_relationships,
)
from ea.domain.audit import (
    AuditAction,
    AuditChannel,
    AuditEvent,
    AuditPage,
    EntityKind,
    FieldChange,
)
from ea.domain.baselines import (
    MAX_BASELINE_DESCRIPTION_LENGTH,
    MAX_BASELINE_NAME_LENGTH,
    Baseline,
    BaselineDiff,
    EntityRef,
    Modified,
)
from ea.domain.change_requests import (
    CONSEQUENCES,
    MAX_CHANGE_ASSESSMENT,
    MAX_CHANGE_DESCRIPTION,
    MAX_CHANGE_ELEMENTS,
    MAX_CHANGE_TITLE,
    ChangeClass,
    ChangeRequestAction,
    ChangeRequestState,
    Consequence,
)
from ea.domain.compliance import (
    CRITERION_TYPES,
    MAX_ASSESSMENT_COMMENT,
    MAX_CONDITIONS,
    MAX_DECISION_NOTE,
    MAX_DISPENSATION_DAYS,
    MAX_JUSTIFICATION,
    MAX_REVIEW_CRITERIA,
    MAX_REVIEW_SUMMARY,
    MAX_REVIEW_TITLE,
    STANDARD_PROPERTY,
    STANDARD_TYPES,
    AssessmentInput,
    ComplianceLevel,
    ContractView,
    DispensationDecision,
    DispensationState,
    ReviewAction,
    ReviewOutcome,
    ReviewState,
    ReviewSummary,
)
from ea.domain.diagram_objects import MAX_OBJECT_TEXT, MAX_WAYPOINTS, ObjectKind
from ea.domain.diagram_objects import DiagramEdge as PlacedEdge
from ea.domain.diagram_objects import DiagramObject as PlacedObject
from ea.domain.diagram_objects import Point as PlacedPoint
from ea.domain.diagram_templates import (
    MAX_SLOTS,
    MAX_TEMPLATE_LINKS,
    MAX_TEMPLATE_OBJECTS,
    Binding,
    DiagramTemplate,
    body_to_json,
)
from ea.domain.diagrams import Diagram, DiagramDetail
from ea.domain.diagrams import DiagramNode as PlacedNode
from ea.domain.documents import Document, DocumentSummary
from ea.domain.exchange import (
    Category,
    ExchangeFormat,
    ImportReport,
    Issue,
    Severity,
)
from ea.domain.external import (
    MAX_ISSUE_BODY_LENGTH,
    MAX_ISSUE_TITLE_LENGTH,
    MAX_REFERENCE_LENGTH,
    MAX_STALE_PAGE,
    MAX_TARGET_LENGTH,
    TARGET_NAME_PATTERN,
    ExternalKind,
    ExternalStatus,
    ExternalView,
    IssuePlan,
    TargetStatus,
)
from ea.domain.files import (
    MAX_FILE_DESCRIPTION_LENGTH,
    MAX_FILE_TAGS,
    MAX_FILE_TITLE_LENGTH,
    MAX_KEY_BYTES,
    MAX_LISTED_ENTRIES,
    MAX_TAG_LENGTH,
    CatalogedFile,
    CatalogedListing,
    FileDetails,
    FileMetadata,
)
from ea.domain.generated_views import Generation, PackageSource, QuerySource, SourceDiff
from ea.domain.generated_views import ViewSource as PlacedSource
from ea.domain.ipam import (
    DEFAULT_VRF,
    RESERVED_PROPERTY,
    AddressLocation,
    Assignment,
    Subnet,
    SubnetDetail,
)
from ea.domain.matrix import MAX_MATRIX_AXIS, AxisSelection, Matrix, MatrixCell
from ea.domain.model import Element, Relationship
from ea.domain.model import StereotypeRef as StereotypeRefModel
from ea.domain.package_versions import (
    MAX_ADR_LENGTH,
    MAX_NOTES_LENGTH,
    MAX_REASON_LENGTH,
    Bump,
    Freezes,
    FrozenBy,
    PackageVersion,
    PublishOutcome,
)
from ea.domain.packages import MAX_MOVE_BATCH, MAX_PACKAGE_NAME_LENGTH, PackageSummary
from ea.domain.portfolio import (
    MAX_CAPABILITIES,
    MAX_PORTFOLIO_APPLICATIONS,
    MAX_RADAR_BLIPS,
    Application,
    Blip,
    CapabilityMap,
    CapabilityNode,
    Portfolio,
    PortfolioCell,
    Quadrant,
    Radar,
    SectorKind,
    Unreadable,
)
from ea.domain.ports import GraphView
from ea.domain.profiles import (
    MAX_NAME_LENGTH,
    MAX_PROPERTIES_PER_STEREOTYPE,
    MAX_STEREOTYPES_PER_PROFILE,
    MAX_TEMPLATE_LENGTH,
    IconKey,
    Profile,
    PropertyKind,
    Stereotype,
    StereotypeProperty,
)
from ea.domain.quality import MAX_FINDINGS, Finding, QualityPage, RuleCode
from ea.domain.query import (
    MAX_PROPERTY_TESTS,
    MAX_PROPERTY_VALUE,
    MAX_RELATION_TESTS,
    QUERY_VERSION,
    Direction,
    ElementQuery,
    PropertyOp,
    PropertyTest,
    QueryOrder,
    RelationTest,
)
from ea.domain.reports import (
    DeliverableTarget,
    ReportFormat,
    ReportRequest,
    ReportSubject,
    ReportTemplate,
    SubjectKind,
    TemplateFamily,
)
from ea.domain.requirements import RESULT_PROPERTY, Coverage, Gap, RequirementTrace, Verification
from ea.domain.saved_queries import (
    MAX_SAVED_QUERY_DESCRIPTION,
    MAX_SAVED_QUERY_NAME_LENGTH,
    SavedQuery,
    SavedQuerySummary,
)
from ea.domain.search import Passage
from ea.domain.timeline import PlateauComparison, PlateauSummary, Roadmap
from ea.domain.togaf import DEFAULT_ROOT_NAME, TogafRepository
from ea.repositories.architecture_store import MAX_TRAVERSAL_DEPTH
from ea.services.baselines import RestoreOutcome
from ea.services.caller import current_caller
from ea.services.change_requests import ChangeRequestView
from ea.services.compliance import DispensationView, ReviewView
from ea.services.engagements import EngagementView

#: Shared constraints, so every endpoint bounds a payload the same way — and so
#: does every MCP tool, which imports these rather than restating them. The two
#: adapters describe a field in their own words (a model and a developer need
#: different sentences) by layering a `Field(description=...)` over the type;
#: the bounds themselves are declared here and nowhere else.
Name = Annotated[str, Field(min_length=1, max_length=200)]
Description = Annotated[str, Field(max_length=2000)]
Documentation = Annotated[str, Field(max_length=20000)]
Properties = Annotated[
    dict[str, str],
    Field(description="Free-form attributes, e.g. owner or criticality."),
]
#: The addressing constraints, bounded once for both adapters (docs/adr/0020).
#: They stop a runaway argument before it reaches the parser; which strings are
#: actually addresses is `domain/ipam.py`'s decision, never restated here.
Vrf = Annotated[
    str,
    Field(
        min_length=1,
        max_length=64,
        description="The routing scope an address is unique in.",
    ),
]
Address = Annotated[str, Field(min_length=2, max_length=64, description="An IPv4 or IPv6 address.")]
Reserved = Annotated[
    str,
    Field(
        max_length=2000,
        description="Addresses set aside, comma-separated: `10.0.1.1, 10.0.1.10-10.0.1.20, "
        "10.0.1.128/25`.",
    ),
]
Cidr = Annotated[
    str,
    Field(
        min_length=2,
        max_length=64,
        description="The prefix itself, e.g. `10.0.1.0/24` or `2001:db8::/64`.",
    ),
]

#: The bounds of a page, a traversal, a name search and a link's label. Plain
#: `Field`s, because `mcp/` takes them as they are; `api/` wraps each one in
#: `Query()`, which keeps the bounds of the type it is laid over.
Limit = Annotated[int, Field(ge=1, le=200)]
Offset = Annotated[int, Field(ge=0)]
Depth = Annotated[int, Field(ge=1, le=MAX_TRAVERSAL_DEPTH)]
Search = Annotated[str, Field(max_length=200)]
#: A day to read the model on (docs/adr/0060): what is outside its `valid_from` /
#: `valid_until` that day is left out. A typed `date`, never free text.
AsOf = Annotated[
    date,
    Field(
        description=(
            "Read the model as it is on this day (YYYY-MM-DD): what is not in service "
            "that day is left out. Leave it out for no date filter."
        )
    ),
]
LinkName = Annotated[str, Field(max_length=200)]
#: The audit filters, bounded once for both adapters (docs/adr/0046). A NUL is
#: refused here because PostgreSQL cannot compare a `text` column to one: it
#: would reach the driver and come back as a 500.
Actor = Annotated[str, Field(max_length=200, pattern=r"^[^\x00]*$")]
RequestIdFilter = Annotated[str, Field(max_length=128, pattern=r"^[^\x00]*$")]
CursorToken = Annotated[str, Field(max_length=512)]
#: The baselines (docs/adr/0047). The lengths are the domain's, imported, so the
#: schema and `Baseline.create` cannot drift into refusing different values.
BaselineName = Annotated[str, Field(min_length=1, max_length=MAX_BASELINE_NAME_LENGTH)]
BaselineDescription = Annotated[str, Field(max_length=MAX_BASELINE_DESCRIPTION_LENGTH)]
BaselineScope = Annotated[
    UUID,
    Field(
        description=(
            "Copy only this package and everything below it; leave out for the whole model."
        )
    ),
]
_BASELINE_SCOPE = (
    "The subtree this baseline copies, as its path was then; null for the whole model."
)
Against = Annotated[
    str,
    Field(max_length=36, description="A baseline id, or `current` for the model as it is now."),
]
#: What a dry run of a restoration hands out (`plan_digest`, a SHA-256) and what
#: applying must hand back.
PlanDigest = Annotated[str, Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")]
#: The revision of an element an approver read (docs/adr/0048): a positive counter.
ExpectedRevision = Annotated[
    int,
    Field(
        ge=1,
        le=2**62,
        description="The `revision` of the element as you read it: required to approve.",
    ),
]

# --- Files in MinIO (docs/adr/0036), and what is known about them (docs/adr/0039) ---
FileKey = Annotated[str, Field(min_length=1, max_length=MAX_KEY_BYTES)]
FilePrefix = Annotated[str, Field(max_length=MAX_KEY_BYTES)]
FileTitle = Annotated[str, Field(max_length=MAX_FILE_TITLE_LENGTH)]
FileDescription = Annotated[str, Field(max_length=MAX_FILE_DESCRIPTION_LENGTH)]
FileTag = Annotated[str, Field(max_length=MAX_TAG_LENGTH)]
FileTags = Annotated[list[FileTag], Field(max_length=MAX_FILE_TAGS)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ElementCreate(_Input):
    """A new architecture element."""

    element_type: ElementType
    name: Name
    description: Description = ""
    documentation: Documentation = ""
    properties: Properties = Field(default_factory=dict)


class ApprovalRequest(_Input):
    """One step of review. `approve` must say which revision the approver read."""

    transition: Transition
    expected_revision: ExpectedRevision | None = None

    @model_validator(mode="after")
    def _approving_names_a_revision(self) -> ApprovalRequest:
        if self.transition is Transition.APPROVE and self.expected_revision is None:
            msg = "approving needs expected_revision, the revision of the element you read"
            raise ValueError(msg)
        return self


class ElementUpdate(_Input):
    """A partial update. An omitted field keeps its stored value.

    `element_type` is absent on purpose: changing it could invalidate
    relationships that already exist, which is a migration and not an edit.
    """

    name: Name | None = None
    description: Description | None = None
    documentation: Documentation | None = None
    properties: Properties | None = None


#: `#rrggbb` only: a colour ends up in an SVG attribute, so anything else is an injection.
Colour = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class StereotypeRef(BaseModel):
    """The stereotype an element carries - enough to draw it, none of its rules."""

    id: UUID
    name: str
    colour: Colour | None
    icon_key: IconKey

    @classmethod
    def of(cls, ref: StereotypeRefModel) -> StereotypeRef:
        return cls(id=ref.id, name=ref.name, colour=ref.colour, icon_key=IconKey(ref.icon_key))


class FrozenByRead(BaseModel):
    package_id: UUID
    path: str
    version: str

    @classmethod
    def of(cls, frozen: FrozenBy) -> FrozenByRead:
        return cls(package_id=frozen.package_id, path=frozen.path, version=frozen.version)


class ElementRead(BaseModel):
    """An element as the API exposes it, layer and aspect resolved for the caller."""

    id: UUID
    element_type: ElementType
    layer: Layer
    aspect: Aspect
    name: str
    description: str
    documentation: str
    properties: dict[str, str]
    stereotypes: list[StereotypeRef]
    package_id: UUID | None
    created_at: datetime
    updated_at: datetime
    approval_state: ApprovalState
    locked: bool
    approved_by: str | None = Field(description="The Keycloak subject that approved it.")
    approved_at: datetime | None
    revision: int = Field(description="Counts the changes to its content; an approval names one.")
    allowed_transitions: list[Transition] = Field(
        description="What the caller may do next with this element: the SPA draws a button each."
    )
    frozen_by: FrozenByRead | None = Field(
        description=(
            "The publication that freezes this element's package: nothing below it can be"
            " written until it is reopened."
        )
    )

    @classmethod
    def of(cls, element: Element, *, freezes: Freezes) -> ElementRead:
        frozen = freezes.get(element.package_id) if element.package_id else None
        # Outside a request nobody is calling, and nothing is offered.
        caller = current_caller.get()
        offered = (
            allowed_transitions(
                element.approval_state, element.locked, caller, frozen=frozen is not None
            )
            if caller is not None
            else ()
        )
        return cls(
            id=element.id,
            element_type=element.element_type,
            layer=element.element_type.layer,
            aspect=element.element_type.aspect,
            name=element.name,
            description=element.description,
            documentation=element.documentation,
            properties=dict(element.properties),
            stereotypes=[StereotypeRef.of(ref) for ref in element.stereotypes],
            package_id=element.package_id,
            created_at=element.created_at,
            updated_at=element.updated_at,
            approval_state=element.approval_state,
            locked=element.locked,
            approved_by=element.approved_by_sub,
            approved_at=element.approved_at,
            revision=element.revision,
            allowed_transitions=list(offered),
            frozen_by=FrozenByRead.of(frozen) if frozen else None,
        )


class ElementPage(BaseModel):
    """One page of the catalogue, with the total so a client can paginate."""

    items: list[ElementRead]
    total: int
    limit: int
    offset: int


class RelationshipCreate(_Input):
    """A new link between two existing elements."""

    relationship_type: RelationshipType
    source_id: UUID
    target_id: UUID
    name: LinkName = ""
    access_type: AccessType | None = Field(
        default=None, description="Only meaningful on an access relationship."
    )
    directed: bool = Field(
        default=False, description="Only meaningful on an association relationship."
    )
    properties: Properties = Field(default_factory=dict)


class RelationshipUpdate(_Input):
    """A partial update of a link. An omitted field keeps its stored value.

    The type and the two ends are absent on purpose: another type or another end is another
    link, and the metamodel has to judge it (`DELETE` then `POST`). `properties`, when given,
    replaces the whole map, as it does on an element.
    """

    name: LinkName | None = None
    access_type: AccessType | None = Field(
        default=None, description="Only meaningful on an access relationship."
    )
    directed: bool | None = Field(
        default=None, description="Only meaningful on an association relationship."
    )
    properties: Properties | None = None

    @model_validator(mode="after")
    def _null_is_not_a_way_to_omit(self) -> RelationshipUpdate:
        """Absent keeps the value; an explicit `null` has no meaning here, so it is refused.

        None of the four fields can be emptied (an access link always has an access type), and
        reading `null` as "omitted" would let a typo pass for a no-op.
        """
        nulled = sorted(name for name in self.model_fields_set if getattr(self, name) is None)
        if nulled:
            msg = f"{', '.join(nulled)} cannot be null: leave a field out to keep it"
            raise ValueError(msg)
        return self


class RelationshipRead(BaseModel):
    id: UUID
    relationship_type: RelationshipType
    source_id: UUID
    target_id: UUID
    source_type: ElementType
    target_type: ElementType
    name: str
    access_type: AccessType | None
    directed: bool
    properties: dict[str, str]
    created_at: datetime

    @classmethod
    def of(cls, relationship: Relationship) -> RelationshipRead:
        return cls(
            id=relationship.id,
            relationship_type=relationship.relationship_type,
            source_id=relationship.source_id,
            target_id=relationship.target_id,
            source_type=relationship.source_type,
            target_type=relationship.target_type,
            name=relationship.name,
            access_type=relationship.access_type,
            directed=relationship.directed,
            properties=dict(relationship.properties),
            created_at=relationship.created_at,
        )


class GraphRead(BaseModel):
    """A sub-graph: the nodes and the edges between them, ready to be drawn."""

    elements: list[ElementRead]
    relationships: list[RelationshipRead]

    @classmethod
    def of(cls, view: GraphView, *, freezes: Freezes) -> GraphRead:
        return cls(
            elements=[ElementRead.of(element, freezes=freezes) for element in view.elements],
            relationships=[
                RelationshipRead.of(relationship) for relationship in view.relationships
            ],
        )


class ElementTypeRead(BaseModel):
    """One entry of the metamodel catalogue, for building a palette in the SPA."""

    value: ElementType
    label: str
    layer: Layer
    aspect: Aspect

    @classmethod
    def of(cls, element_type: ElementType) -> ElementTypeRead:
        return cls(
            value=element_type,
            label=element_type.label,
            layer=element_type.layer,
            aspect=element_type.aspect,
        )


class RelationshipTypeRead(BaseModel):
    """One relationship type, with what the metamodel says about using it.

    `label` stays out on purpose: the display form is the client's business —
    the SPA writes these as French verbs — while the family, the strength and
    the direction of dependency are facts of ArchiMate the backend owns.
    """

    value: RelationshipType
    category: RelationshipCategory
    strength: int = Field(description="Higher binds tighter; a derived chain keeps the weakest.")
    impact_follows_direction: bool = Field(
        description="Whether an outage at the source propagates along the arrow."
    )

    @classmethod
    def of(cls, relationship: RelationshipType) -> RelationshipTypeRead:
        return cls(
            value=relationship,
            category=relationship.category,
            strength=relationship.strength,
            impact_follows_direction=relationship.impact_follows_direction,
        )


class MetamodelRead(BaseModel):
    """Everything a client needs to render and validate the ArchiMate palette."""

    element_types: list[ElementTypeRead]
    relationship_types: list[RelationshipTypeRead]
    layers: list[Layer]

    @classmethod
    def snapshot(cls) -> MetamodelRead:
        """The whole palette, read off the metamodel rather than listed here.

        A classmethod rather than a route body because two adapters answer this
        question — `GET /metamodel` and the `describe_metamodel` tool — and the
        61 types are exactly the kind of list `CLAUDE.md` refuses to see twice.
        """
        return cls(
            element_types=[ElementTypeRead.of(element_type) for element_type in ElementType],
            relationship_types=[
                RelationshipTypeRead.of(relationship) for relationship in RelationshipType
            ],
            layers=list(Layer),
        )


class ViewpointRead(BaseModel):
    """One viewpoint of Appendix C (docs/adr/0081): who it is for, and what it may show.

    `element_types` is the **effective** list - junction and grouping included - in the order
    of `/metamodel`, so a client hands it as it is to `GET /elements?element_type=`.
    """

    id: ViewpointId
    name: str
    category: ViewpointCategory
    stakeholders: list[str]
    concerns: list[str]
    element_types: list[ElementType]
    relationship_types: list[RelationshipType]

    @classmethod
    def of(cls, viewpoint: Viewpoint) -> ViewpointRead:
        permitted = viewpoint.permitted_element_types
        return cls(
            id=viewpoint.id,
            name=viewpoint.name,
            category=viewpoint.category,
            stakeholders=list(viewpoint.stakeholders),
            concerns=list(viewpoint.concerns),
            element_types=[t for t in ElementType if t in permitted],
            relationship_types=[r for r in RelationshipType if r in viewpoint.relationship_types],
        )


class RelationshipRuleRead(BaseModel):
    """Which relationships one source type may open toward one target type."""

    target: ElementType
    relationships: list[RelationshipType]


class RelationshipMatrixRead(BaseModel):
    """One row of the 61x61 matrix of Appendix B, derived from the rules.

    A row rather than the whole matrix: 3721 cells is a payload nobody reads,
    and a client always draws one source at a time.
    """

    source: ElementType
    rules: list[RelationshipRuleRead]

    @classmethod
    def for_source(cls, source: ElementType) -> RelationshipMatrixRead:
        """The row of the matrix for one source type, computed from the rules."""
        return cls(
            source=source,
            rules=[
                RelationshipRuleRead(
                    target=target,
                    relationships=list(permitted_relationships(source, target)),
                )
                for target in ElementType
            ],
        )


class DocumentSummaryRead(BaseModel):
    """One attached markdown file, as a listing shows it — without its content.

    The content is deliberately absent: a listing exists to name the files, and
    a client that received ten bodies to draw ten names would download
    megabytes to render a list. `GET /documents/{id}` is the read that carries
    the text.
    """

    id: UUID
    element_id: UUID
    filename: str
    byte_size: int = Field(description="Size of the stored markdown, in bytes.")
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, summary: DocumentSummary) -> DocumentSummaryRead:
        return cls(
            id=summary.id,
            element_id=summary.element_id,
            filename=summary.filename,
            byte_size=summary.byte_size,
            created_at=summary.created_at,
            updated_at=summary.updated_at,
        )


class DocumentRead(BaseModel):
    """One attached markdown file, content included — the whole document.

    Not a subclass of the summary above: it would inherit an `of` that builds
    it from a `DocumentSummary`, which has no content to give it.
    """

    id: UUID
    element_id: UUID
    filename: str
    byte_size: int = Field(description="Size of the stored markdown, in bytes.")
    created_at: datetime
    updated_at: datetime
    content: str = Field(description="The markdown itself, as text.")

    @classmethod
    def of(cls, document: Document) -> DocumentRead:
        return cls(
            id=document.id,
            element_id=document.element_id,
            filename=document.filename,
            byte_size=document.byte_size,
            created_at=document.created_at,
            updated_at=document.updated_at,
            content=document.content,
        )


class FileDetailsWrite(_Input):
    """What a person writes about a file — replaced whole, never merged.

    Every field has a default, so a body naming only `tags` clears the title:
    the whole description is what is sent, which is the only shape a client can
    implement without reading the current values first.
    """

    title: FileTitle = ""
    description: FileDescription = ""
    tags: FileTags = Field(default_factory=list)

    def details(self) -> FileDetails:
        return FileDetails(title=self.title, description=self.description, tags=tuple(self.tags))


class FileMetadataRead(BaseModel):
    """What PostgreSQL knows about one file of the bucket — see docs/adr/0039.

    `etag` is deliberately absent: it is how a reconcile tells a replaced object
    from an untouched one, and means nothing to a client. `sha256` is here
    because "the same file under another name" is a question a person asks; it
    is `null` for a file this API never received, which is an honest unknown
    rather than a digest nobody computed.
    """

    title: str
    description: str
    tags: list[str]
    uploaded_by: str = Field(
        description="The username of whoever uploaded it, empty for a file "
        "written straight into the bucket."
    )
    sha256: str | None = Field(
        description="Hex digest of the file's bytes, null when this API never received them."
    )
    created_at: datetime = Field(description="When this catalogue first saw the file.")
    updated_at: datetime

    @classmethod
    def of(cls, metadata: FileMetadata) -> FileMetadataRead:
        return cls(
            title=metadata.details.title,
            description=metadata.details.description,
            tags=list(metadata.details.tags),
            uploaded_by=metadata.uploaded_by,
            sha256=metadata.sha256,
            created_at=metadata.created_at,
            updated_at=metadata.updated_at,
        )


class FileRead(BaseModel):
    """One file of the bucket, as a listing or an upload describes it — never its bytes.

    `metadata` is `null` for a file the bucket holds and the catalogue has not
    heard of — one the pipeline or the MinIO console wrote. That is a file with
    no description, never a missing file: the bytes are what exist.
    """

    key: str = Field(description="The full path in the bucket, folders included.")
    name: str = Field(description="The last segment of the key.")
    size: int = Field(description="Size of the stored file, in bytes.")
    last_modified: datetime
    content_type: str
    metadata: FileMetadataRead | None = None

    @classmethod
    def of(cls, cataloged: CatalogedFile) -> FileRead:
        stored = cataloged.stored
        return cls(
            key=stored.key,
            name=stored.name,
            size=stored.size,
            last_modified=stored.last_modified,
            content_type=stored.content_type,
            metadata=(
                None if cataloged.metadata is None else FileMetadataRead.of(cataloged.metadata)
            ),
        )


class FileListingRead(BaseModel):
    """One folder: its sub-folders, then its files."""

    prefix: str
    folders: list[str] = Field(description="Each sub-folder as a full prefix ending in `/`.")
    files: list[FileRead]
    truncated: bool = Field(
        description=f"True when only the first {MAX_LISTED_ENTRIES} entries are listed."
    )

    @classmethod
    def of(cls, listing: CatalogedListing) -> FileListingRead:
        return cls(
            prefix=listing.prefix,
            folders=list(listing.folders),
            files=[FileRead.of(found) for found in listing.files],
            truncated=listing.truncated,
        )


class ReconcileRead(BaseModel):
    """What one pass of the file catch-up changed — see docs/adr/0039."""

    recorded: int = Field(description="Files the catalogue had never heard of.")
    forgotten: int = Field(description="Rows whose file is no longer in the bucket.")


class PassageRead(BaseModel):
    """One hit of a document search: a passage, and how close it came.

    A passage and not a file, which is the whole point of docs/adr/0019: an
    answer naming `runbook.md` leaves the reader to find the paragraph, and a
    caller that had to read a megabyte to check one sentence has not been
    helped.

    The element is named by id. Names live in the graph, and decorating a
    passage query with a read of the graph would make every search pay for a
    field the caller may not want — `get_element` is one call away when it
    does.

    It lives here, with the API's other read models, though no route serves it
    yet: it is the shape a passage has, and keeping it here is what stops the
    MCP adapter from growing a private rendering of the same thing.
    """

    document_id: UUID
    element_id: UUID
    filename: str
    trail: str = Field(
        description="Where the passage sits, e.g. `runbook.md > Incidents > Escalation`."
    )
    heading_path: list[str] = Field(description="The headings above the passage, outermost first.")
    text: str = Field(description="The passage itself, as markdown.")
    score: float = Field(description="Cosine similarity to the question; larger is closer.")

    @classmethod
    def of(cls, passage: Passage) -> PassageRead:
        return cls(
            document_id=passage.document_id,
            element_id=passage.element_id,
            filename=passage.filename,
            trail=passage.trail,
            heading_path=list(passage.heading_path),
            text=passage.text,
            score=passage.score,
        )


class ErrorResponse(BaseModel):
    """The single error envelope every failing endpoint returns."""

    error: str = Field(description="Stable machine-readable code.")
    detail: str = Field(description="Human-readable message, safe to display.")
    missing: list[str] | None = Field(
        default=None,
        description="With `phase_incomplete` only: the deliverable kinds a phase still awaits.",
    )


class MeRead(BaseModel):
    """The caller, as far as the SPA needs to know it."""

    username: str
    can_write: bool
    can_approve: bool


# --- IP address management (docs/adr/0020) --------------------------------
# An address is an attribute of an element, so these read models name the
# element rather than wrapping one: a client drawing an inventory wants the
# host's name beside its address, and `ElementRead` in every row would be the
# same catalogue served three times.


class SubnetCreate(_Input):
    """A new subnet: a `communication_network` element carrying a prefix."""

    name: Name
    cidr: Cidr
    vrf: Vrf = DEFAULT_VRF
    reserved: Reserved = ""
    description: Description = ""


class AddressAssign(_Input):
    """One address, given to one element."""

    element_id: UUID
    address: Address
    vrf: Vrf = DEFAULT_VRF


class AddressAllocate(_Input):
    """Whichever address the subnet has free next, given to one element."""

    element_id: UUID


class SubnetRead(BaseModel):
    """A subnet and how full it is.

    `capacity` is what the prefix can hand out at all, `reserved` what is set
    aside by hand, `used` what is assigned and `free` what is left — four
    numbers rather than a percentage, because a client that only has the
    percentage cannot say "three addresses left" and that is the sentence
    somebody acts on.
    """

    element_id: UUID
    name: str
    description: str
    cidr: str
    vrf: str
    version: int = Field(description="4 or 6.")
    capacity: int
    reserved: int
    used: int
    free: int
    reservations: str = Field(
        description="The reservations exactly as written, so a client can edit them back."
    )

    @classmethod
    def of(cls, subnet: Subnet) -> SubnetRead:
        return cls(
            element_id=subnet.element.id,
            name=subnet.element.name,
            description=subnet.element.description,
            cidr=subnet.network.prefix.with_prefixlen,
            vrf=subnet.network.vrf,
            version=subnet.network.prefix.version,
            capacity=subnet.network.capacity,
            reserved=subnet.network.reserved_count,
            used=subnet.used,
            free=subnet.free,
            reservations=subnet.element.properties.get(RESERVED_PROPERTY, ""),
        )


class AddressRead(BaseModel):
    """One assigned address, with the element answering on it."""

    address: str
    vrf: str
    version: int
    element_id: UUID
    element_name: str
    element_type: ElementType
    subnet_id: UUID | None = Field(
        description="The subnet element this address falls in, if one is declared."
    )

    @classmethod
    def of(cls, assignment: Assignment) -> AddressRead:
        return cls(
            address=str(assignment.address),
            vrf=assignment.vrf,
            version=assignment.address.version,
            element_id=assignment.element.id,
            element_name=assignment.element.name,
            element_type=assignment.element.element_type,
            subnet_id=assignment.subnet_id,
        )


class SubnetDetailRead(BaseModel):
    """A subnet with its occupants and the address it would hand out next."""

    subnet: SubnetRead
    addresses: list[AddressRead]
    next_free: str | None = Field(description="Absent when the subnet is full.")

    @classmethod
    def of(cls, detail: SubnetDetail) -> SubnetDetailRead:
        return cls(
            subnet=SubnetRead.of(detail.subnet),
            addresses=[AddressRead.of(assignment) for assignment in detail.addresses],
            next_free=str(detail.next_free) if detail.next_free is not None else None,
        )


class AddressLocationRead(BaseModel):
    """The answer to "this address, that is what?" — in one payload.

    The assignment says which element answers; the graph says what that element
    is wired to, so the sentence "10.0.1.12 is srv-app-01, and Billing runs on
    it" can be written without a second call.
    """

    address: AddressRead
    graph: GraphRead

    @classmethod
    def of(cls, location: AddressLocation, *, freezes: Freezes) -> AddressLocationRead:
        return cls(
            address=AddressRead.of(location.assignment),
            graph=GraphRead.of(location.graph, freezes=freezes),
        )


# --- Saved diagrams (docs/adr/0031) ---------------------------------------
# A diagram is a view: its read model carries the elements and relationships
# it shows as the catalogue's own `ElementRead` and `RelationshipRead`, so the
# SPA draws a box from exactly what the catalogue would show.

#: A diagram a person can still read. Past this it is an export, not a view.
MAX_DIAGRAM_NODES: Final = 500
#: How far from the origin a box may sit, in canvas units, either way.
MAX_COORDINATE: Final = 100_000
Coordinate = Annotated[float, Field(ge=-MAX_COORDINATE, le=MAX_COORDINATE, allow_inf_nan=False)]
#: How small and how large a box may be drawn, in canvas units, either side.
MIN_BOX_SIZE: Final = 20
MAX_BOX_SIZE: Final = 5_000
BoxSize = Annotated[float, Field(ge=MIN_BOX_SIZE, le=MAX_BOX_SIZE, allow_inf_nan=False)]
#: Notes and groups on one diagram, and the links whose route was changed.
MAX_DIAGRAM_OBJECTS: Final = 500
MAX_DIAGRAM_EDGES: Final = 2_000
#: Stacking order, either way. Only the order matters, not the number.
ZIndex = Annotated[int, Field(ge=-10_000, le=10_000)]
Revision = Annotated[int, Field(ge=0)]
ObjectText = Annotated[str, Field(max_length=MAX_OBJECT_TEXT)]


_VIEWPOINT = "An ArchiMate viewpoint (`GET /metamodel/viewpoints`); null: any element."


class DiagramCreate(_Input):
    name: Name
    description: Description = ""
    package_id: UUID | None = None
    viewpoint: ViewpointId | None = Field(default=None, description=_VIEWPOINT)


class DiagramUpdate(_Input):
    """A partial update. An omitted field keeps its stored value.

    `package_id` is three-valued like a package's `parent_id`: absent keeps the
    package, `null` puts the diagram at the root. `viewpoint` too: absent keeps it,
    `null` removes it.
    """

    name: Name | None = None
    description: Description | None = None
    package_id: UUID | None = None
    viewpoint: ViewpointId | None = Field(default=None, description=_VIEWPOINT)


class DiagramNode(_Input):
    """One box: an element, the top-left corner of the box and its size, in canvas units."""

    element_id: UUID
    x: Coordinate
    y: Coordinate
    # Required, not defaulted: a default would split this model into an input
    # and an output schema, and rename the type the SPA imports.
    width: BoxSize
    height: BoxSize
    parent_object_id: UUID | None
    z: ZIndex

    @classmethod
    def of(cls, node: PlacedNode) -> DiagramNode:
        return cls(
            element_id=node.element_id,
            x=node.x,
            y=node.y,
            width=node.width,
            height=node.height,
            parent_object_id=node.parent_object_id,
            z=node.z,
        )

    def placed(self) -> PlacedNode:
        return PlacedNode(
            element_id=self.element_id,
            x=self.x,
            y=self.y,
            width=self.width,
            height=self.height,
            parent_object_id=self.parent_object_id,
            z=self.z,
        )


class DiagramPoint(_Input):
    x: Coordinate
    y: Coordinate


class DiagramEdge(_Input):
    """The route of one link on this diagram. A link with no row is drawn straight."""

    relationship_id: UUID
    waypoints: Annotated[list[DiagramPoint], Field(max_length=MAX_WAYPOINTS)]

    @classmethod
    def of(cls, edge: PlacedEdge) -> DiagramEdge:
        return cls(
            relationship_id=edge.relationship_id,
            waypoints=[DiagramPoint(x=p.x, y=p.y) for p in edge.waypoints],
        )

    def placed(self) -> PlacedEdge:
        return PlacedEdge(
            relationship_id=self.relationship_id,
            waypoints=tuple(PlacedPoint(x=p.x, y=p.y) for p in self.waypoints),
        )


class DiagramObject(_Input):
    """A note (its text is the body) or a group (its text is the title). Never a fact."""

    id: UUID
    kind: ObjectKind
    x: Coordinate
    y: Coordinate
    width: BoxSize
    height: BoxSize
    text: ObjectText
    colour: Colour | None
    z: ZIndex
    parent_id: UUID | None
    anchor_element_id: UUID | None

    @classmethod
    def of(cls, item: PlacedObject) -> DiagramObject:
        return cls(
            id=item.id,
            kind=item.kind,
            x=item.x,
            y=item.y,
            width=item.width,
            height=item.height,
            text=item.text,
            colour=item.colour,
            z=item.z,
            parent_id=item.parent_id,
            anchor_element_id=item.anchor_element_id,
        )

    def placed(self) -> PlacedObject:
        return PlacedObject(
            id=self.id,
            kind=self.kind,
            x=self.x,
            y=self.y,
            width=self.width,
            height=self.height,
            text=self.text,
            colour=self.colour,
            z=self.z,
            parent_id=self.parent_id,
            anchor_element_id=self.anchor_element_id,
        )


class DiagramLayout(_Input):
    """The whole scene of a diagram, replacing the stored one — against the revision the client saw.

    Every field is required, empty lists included: an optional one would split
    this model into `-Input` and `-Output` schemas (docs/adr/0035).
    """

    revision: Revision
    nodes: Annotated[list[DiagramNode], Field(max_length=MAX_DIAGRAM_NODES)]
    objects: Annotated[list[DiagramObject], Field(max_length=MAX_DIAGRAM_OBJECTS)]
    edges: Annotated[list[DiagramEdge], Field(max_length=MAX_DIAGRAM_EDGES)]


class ViewSource(_Input):
    """Where a generated view reads its members: a saved query, or a package.

    Exactly one of the two ids. Both fields are required (nullable) so the
    model is one schema for the request and for the answer.
    """

    query_id: UUID | None
    package_id: UUID | None
    recursive: bool

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.query_id is None) == (self.package_id is None):
            msg = "name a saved query or a package, not both and not neither"
            raise ValueError(msg)
        if self.query_id is not None and self.recursive:
            msg = "`recursive` applies to a package"
            raise ValueError(msg)
        return self

    @classmethod
    def of(cls, source: PlacedSource) -> ViewSource:
        if isinstance(source, QuerySource):
            return cls(query_id=source.query_id, package_id=None, recursive=False)
        return cls(query_id=None, package_id=source.package_id, recursive=source.recursive)

    def placed(self) -> PlacedSource:
        if self.query_id is not None:
            return QuerySource(self.query_id)
        if self.package_id is None:
            msg = "a source names a saved query or a package"
            raise ValueError(msg)
        return PackageSource(self.package_id, self.recursive)


class DiagramGenerate(_Input):
    name: Name
    source: ViewSource
    viewpoint: ViewpointId | None = Field(default=None, description=_VIEWPOINT)


class DiagramFreeze(_Input):
    """The layout the SPA computed for a live view, stored when it is frozen.

    `revision` is the one the client read: a view somebody froze or thawed meanwhile is a 409.
    """

    revision: Revision
    nodes: Annotated[list[DiagramNode], Field(max_length=MAX_DIAGRAM_NODES)]


class DiagramUnfreeze(_Input):
    revision: Revision
    discard_annotations: bool


class SourceDiffRead(BaseModel):
    added: list[ElementRead]
    removed: list[UUID]

    @classmethod
    def of(cls, diff: SourceDiff, *, freezes: Freezes) -> SourceDiffRead:
        return cls(
            added=[ElementRead.of(e, freezes=freezes) for e in diff.added],
            removed=list(diff.removed),
        )


class DiagramSummaryRead(BaseModel):
    id: UUID
    name: str
    description: str
    node_count: int
    package_id: UUID | None
    generation: Generation | None
    viewpoint: ViewpointId | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, diagram: Diagram) -> DiagramSummaryRead:
        return cls(
            id=diagram.id,
            name=diagram.name,
            description=diagram.description,
            node_count=diagram.node_count,
            package_id=diagram.package_id,
            generation=diagram.generation,
            viewpoint=diagram.viewpoint,
            created_at=diagram.created_at,
            updated_at=diagram.updated_at,
        )


class DiagramRead(BaseModel):
    """A diagram opened: its boxes, the elements they show, the links between them."""

    id: UUID
    name: str
    description: str
    created_at: datetime
    updated_at: datetime
    package_id: UUID | None
    generation: Generation | None
    source: ViewSource | None
    viewpoint: ViewpointId | None
    outside_viewpoint_element_ids: list[UUID] = Field(
        description=(
            "Boxes whose element type the declared viewpoint does not show: drawn, kept,"
            " and reported by the quality rule `outside_viewpoint`."
        )
    )
    revision: int = Field(
        description="Send it back with the next PUT /layout: a stale one is a 409."
    )
    nodes: list[DiagramNode]
    objects: list[DiagramObject]
    edges: list[DiagramEdge]
    elements: list[ElementRead]
    relationships: list[RelationshipRead] = Field(
        description="Only the relationships whose two ends are both on the diagram."
    )
    inactive_element_ids: list[UUID] = Field(
        default_factory=list,
        description="Boxes whose element is not in service on the requested `as_of` day.",
    )
    inactive_relationship_ids: list[UUID] = Field(
        default_factory=list,
        description="Links out of period on `as_of`, or whose either end is.",
    )
    frozen_by: FrozenByRead | None = Field(
        description=(
            "The publication that freezes this diagram's package: nothing below it can be"
            " written until it is reopened."
        )
    )

    @classmethod
    def of(cls, detail: DiagramDetail, *, freezes: Freezes) -> DiagramRead:
        diagram = detail.diagram
        frozen = freezes.get(diagram.package_id) if diagram.package_id else None
        return cls(
            id=diagram.id,
            name=diagram.name,
            description=diagram.description,
            created_at=diagram.created_at,
            updated_at=diagram.updated_at,
            package_id=diagram.package_id,
            generation=diagram.generation,
            source=ViewSource.of(diagram.source) if diagram.source else None,
            viewpoint=diagram.viewpoint,
            outside_viewpoint_element_ids=sorted(detail.outside_viewpoint, key=str),
            revision=diagram.revision,
            nodes=[DiagramNode.of(node) for node in detail.nodes],
            objects=[DiagramObject.of(item) for item in detail.objects],
            edges=[DiagramEdge.of(edge) for edge in detail.edges],
            elements=[ElementRead.of(e, freezes=freezes) for e in detail.graph.elements],
            relationships=[RelationshipRead.of(link) for link in detail.graph.relationships],
            inactive_element_ids=sorted(detail.inactive_elements, key=str),
            inactive_relationship_ids=sorted(detail.inactive_relationships, key=str),
            frozen_by=FrozenByRead.of(frozen) if frozen else None,
        )


# --- Packages: the classification tree ---------------------------------------
# A package files elements and diagrams; it is not an ArchiMate element and
# has no relationship. The bounds come from `domain/packages.py`, which the
# services need too; they are re-declared as Pydantic types here, once, for
# both adapters.

PackageName = Annotated[
    str, Field(min_length=1, max_length=MAX_PACKAGE_NAME_LENGTH, pattern=r"^[^/]+$")
]
#: What an agent or a query string says where a body would say `null`.
ROOT_PACKAGE: Final = "root"
PackageTarget = Annotated[
    str,
    Field(
        min_length=1,
        max_length=36,
        description="The id of a package, or `root` for the top of the tree.",
    ),
]


def package_target(value: str) -> UUID | None:
    """`root` is the top of the tree (`None`); anything else must be a package id.

    One parser for both adapters: `DELETE /packages/{id}?move_contents_to=` and
    the MCP tools cannot express "the root" as `null`, so they say `root`.
    """
    if value == ROOT_PACKAGE:
        return None
    try:
        return UUID(value)
    except ValueError:
        msg = f"expected a package id or {ROOT_PACKAGE!r}, got {value!r}"
        raise ValueError(msg) from None


class PackageCreate(_Input):
    name: PackageName
    description: Description = ""
    parent_id: UUID | None = None


class PackageUpdate(_Input):
    """A partial update.

    `parent_id` is three-valued: absent keeps the parent, `null` puts the
    package at the root, an id moves it there — which is why the route reads
    `model_fields_set` rather than the value.
    """

    name: PackageName | None = None
    description: Description | None = None
    parent_id: UUID | None = None


class PackageRead(BaseModel):
    id: UUID
    parent_id: UUID | None
    name: str
    description: str
    path: str = Field(description="Names from the root down, e.g. `Finance / Budget`.")
    element_count: int = Field(description="Elements filed directly in this package.")
    diagram_count: int = Field(description="Diagrams filed directly in this package.")
    child_count: int = Field(description="Packages directly below this one.")
    frozen_version: str | None = Field(
        description="The version in force on this very package, if it was published on its own."
    )
    frozen_by: FrozenByRead | None = Field(
        description="The publication that freezes this package: itself or an ancestor."
    )
    allowed_actions: list[Literal["publish", "reopen"]] = Field(
        description="The gestures offered to the caller; the server decides, the client draws."
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, summary: PackageSummary) -> PackageRead:
        package = summary.package
        return cls(
            id=package.id,
            parent_id=package.parent_id,
            name=package.name,
            description=package.description,
            path=summary.path,
            element_count=summary.counts.elements,
            diagram_count=summary.counts.diagrams,
            child_count=summary.counts.children,
            frozen_version=summary.own_version,
            frozen_by=FrozenByRead.of(summary.frozen_by) if summary.frozen_by else None,
            allowed_actions=cast("list[Literal['publish', 'reopen']]", list(summary.actions)),
            created_at=package.created_at,
            updated_at=package.updated_at,
        )


class TogafRepositoryCreate(_Input):
    """Lay out the TOGAF Architecture Repository under a package at the top of the tree."""

    root_name: PackageName = Field(
        default=DEFAULT_ROOT_NAME,
        description="The package the skeleton goes under; matched by name if it exists.",
    )


class TogafPackageRead(BaseModel):
    id: UUID
    path: str = Field(description="Names from the root down, as the tree shows them.")
    created: bool = Field(description="False: the package was already there and left as it was.")


class TogafProfileRead(BaseModel):
    id: UUID
    created: bool
    stereotypes_added: list[str] = Field(
        description="The stereotypes this call added; one already there is never changed."
    )


class TogafRepositoryRead(BaseModel):
    """What the call created and what it found: running it again creates nothing."""

    root_id: UUID
    packages: list[TogafPackageRead] = Field(description="The skeleton, parents first.")
    profile: TogafProfileRead

    @classmethod
    def of(cls, outcome: TogafRepository) -> TogafRepositoryRead:
        return cls(
            root_id=outcome.root_id,
            packages=[
                TogafPackageRead(id=p.id, path=p.path, created=p.created) for p in outcome.packages
            ],
            profile=TogafProfileRead(
                id=outcome.profile.id,
                created=outcome.profile.created,
                stereotypes_added=list(outcome.profile.stereotypes_added),
            ),
        )


PublicationNotes = Annotated[str, Field(max_length=MAX_NOTES_LENGTH)]
PublicationAdr = Annotated[str, Field(max_length=MAX_ADR_LENGTH)]
ReopeningReason = Annotated[str, Field(max_length=MAX_REASON_LENGTH)]


class PublishPackage(_Input):
    bump: Bump
    notes: PublicationNotes
    adr: PublicationAdr | None = None
    dry_run: bool = Field(default=True, description="A preview unless told otherwise.")


class ReopenPackage(_Input):
    reason: ReopeningReason


class PublicationPreviewRead(BaseModel):
    version: str
    bump: Bump
    elements: int
    relationships: int
    boxes: int
    diagrams: int


class PackageVersionRead(BaseModel):
    id: UUID
    package_id: UUID
    version: str
    bump: Bump
    notes: str
    adr: str | None
    baseline_id: UUID
    elements: int
    relationships: int
    boxes: int
    published_by: str
    published_at: datetime
    publish_audit_event_id: UUID | None
    reopened_by: str | None
    reopened_at: datetime | None
    reopen_reason: str | None
    reopen_audit_event_id: UUID | None

    @classmethod
    def of(cls, version: PackageVersion) -> PackageVersionRead:
        return cls(
            id=version.id,
            package_id=version.package_id,
            version=version.version,
            bump=version.bump,
            notes=version.notes,
            adr=version.adr,
            baseline_id=version.baseline_id,
            elements=version.element_count,
            relationships=version.relationship_count,
            boxes=version.box_count,
            published_by=version.published_by,
            published_at=version.published_at,
            publish_audit_event_id=version.publish_audit_event_id,
            reopened_by=version.reopened_by,
            reopened_at=version.reopened_at,
            reopen_reason=version.reopen_reason,
            reopen_audit_event_id=version.reopen_audit_event_id,
        )


class PublishResult(BaseModel):
    preview: PublicationPreviewRead
    published: PackageVersionRead | None

    @classmethod
    def of(cls, outcome: PublishOutcome) -> PublishResult:
        # The stored version is authoritative once published; the preview is advisory.
        return cls(
            preview=PublicationPreviewRead(**asdict(outcome.preview)),
            published=PackageVersionRead.of(outcome.published) if outcome.published else None,
        )


class MoveElements(_Input):
    """File up to `MAX_MOVE_BATCH` elements in a package, or at the root."""

    element_ids: Annotated[list[UUID], Field(min_length=1, max_length=MAX_MOVE_BATCH)]
    package_id: UUID | None = Field(description="The package, or `null` for the root.")


# --- Structured search ------------------------------------------------------
# `ElementQuerySchema` is the strict translation of `domain.query.ElementQuery`,
# and its dump is the form a saved query is stored in. Every field is required
# and none has a default, on purpose: it is both a request body and (in a saved
# query) a response, and a default would split the component into an input and
# an output type in the OpenAPI document and rename what the SPA imports — the
# reason `DiagramNode` is built the same way. The SPA and the MCP tools always
# build the whole object.

PropertyKey = Annotated[
    str,
    Field(
        min_length=1,
        max_length=63,
        pattern=r"^[A-Za-z][A-Za-z0-9_]{0,62}$",
        description="The name of a user-defined attribute: letters, digits, underscores.",
    ),
]
PropertyValue = Annotated[str, Field(max_length=MAX_PROPERTY_VALUE)]


class PropertyTestSchema(_Input):
    """One test on a user-defined attribute.

    `value` is required by `eq` and `contains`, refused by the others.
    """

    key: PropertyKey
    op: PropertyOp
    value: PropertyValue | None

    def to_domain(self) -> PropertyTest:
        return PropertyTest(key=self.key, op=self.op, value=self.value)


class RelationTestSchema(_Input):
    """Whether an element has (or has no) relationship of one type, optionally to one type."""

    relationship_type: RelationshipType
    direction: Direction
    present: bool = Field(description="`false` finds the elements that have no such link.")
    other_type: ElementType | None = Field(description="The type at the far end, if it matters.")

    def to_domain(self) -> RelationTest:
        return RelationTest(
            relationship_type=self.relationship_type,
            direction=self.direction,
            present=self.present,
            other_type=self.other_type,
        )


class ElementQuerySchema(_Input):
    """A structured search of the catalogue; every criterion is combined with AND."""

    version: Literal[1]
    element_types: Annotated[list[ElementType], Field(max_length=len(ElementType))]
    layers: Annotated[list[Layer], Field(max_length=len(Layer))]
    text: Search | None
    package_id: UUID | None
    include_subpackages: bool
    root_only: bool
    properties: Annotated[list[PropertyTestSchema], Field(max_length=MAX_PROPERTY_TESTS)]
    relations: Annotated[list[RelationTestSchema], Field(max_length=MAX_RELATION_TESTS)]
    order: QueryOrder
    limit: Limit
    offset: Offset

    def to_domain(self) -> ElementQuery:
        """The validated domain object — where `root_only` + `package_id` is refused."""
        return ElementQuery(
            element_types=tuple(self.element_types),
            layers=tuple(self.layers),
            text=self.text,
            package_id=self.package_id,
            include_subpackages=self.include_subpackages,
            root_only=self.root_only,
            properties=tuple(test.to_domain() for test in self.properties),
            relations=tuple(test.to_domain() for test in self.relations),
            order=self.order,
            limit=self.limit,
            offset=self.offset,
        )

    @classmethod
    def of(cls, query: ElementQuery) -> ElementQuerySchema:
        return cls(
            version=QUERY_VERSION,
            element_types=list(query.element_types),
            layers=list(query.layers),
            text=query.text,
            package_id=query.package_id,
            include_subpackages=query.include_subpackages,
            root_only=query.root_only,
            properties=[
                PropertyTestSchema(key=test.key, op=test.op, value=test.value)
                for test in query.properties
            ],
            relations=[
                RelationTestSchema(
                    relationship_type=test.relationship_type,
                    direction=test.direction,
                    present=test.present,
                    other_type=test.other_type,
                )
                for test in query.relations
            ],
            order=query.order,
            limit=query.limit,
            offset=query.offset,
        )


# --- Saved queries -------------------------------------------------------------
# Shared by every reader; `created_by` is read from the caller, so the body has
# no such field (and `extra="forbid"` turns an attempt to send one into a 422).
# The bounds are the domain's, imported rather than restated, like the packages'.

SavedQueryName = Annotated[str, Field(min_length=1, max_length=MAX_SAVED_QUERY_NAME_LENGTH)]
SavedQueryDescription = Annotated[str, Field(max_length=MAX_SAVED_QUERY_DESCRIPTION)]


class SavedQueryCreate(_Input):
    name: SavedQueryName
    description: SavedQueryDescription = ""
    query: ElementQuerySchema


class SavedQueryUpdate(_Input):
    """A partial update. An omitted field keeps its stored value."""

    name: SavedQueryName | None = None
    description: SavedQueryDescription | None = None
    query: ElementQuerySchema | None = None


class SavedQuerySummaryRead(BaseModel):
    id: UUID
    name: str
    description: str
    created_by: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, summary: SavedQuerySummary) -> SavedQuerySummaryRead:
        return cls(
            id=summary.id,
            name=summary.name,
            description=summary.description,
            created_by=summary.created_by,
            created_at=summary.created_at,
            updated_at=summary.updated_at,
        )


class SavedQueryRead(SavedQuerySummaryRead):
    query: ElementQuerySchema

    @classmethod
    def read(cls, saved: SavedQuery) -> SavedQueryRead:
        return cls(
            **SavedQuerySummaryRead.of(saved.summary).model_dump(),
            query=ElementQuerySchema.of(saved.query),
        )


# --- The audit trail (docs/adr/0046) ----------------------------------------


class FieldChangeRead(BaseModel):
    field: str
    before: Any = None
    after: Any = None


class AuditEventRead(BaseModel):
    """One use case that changed the catalogue — the diff is computed server-side,
    so a client displays it and never decides what counts as a change."""

    id: UUID
    at: datetime
    actor_sub: str
    actor_name: str
    action: AuditAction
    entity_kind: EntityKind
    entity_id: UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    request_id: str
    channel: AuditChannel
    correlation: str | None
    changes: list[FieldChangeRead]

    @classmethod
    def of(cls, event: AuditEvent) -> AuditEventRead:
        return cls(
            id=event.id,
            at=event.at,
            actor_sub=event.actor_sub,
            actor_name=event.actor_name,
            action=event.action,
            entity_kind=event.entity_kind,
            entity_id=event.entity_id,
            before=dict(event.before) if event.before is not None else None,
            after=dict(event.after) if event.after is not None else None,
            request_id=event.request_id,
            channel=event.channel,
            correlation=event.correlation,
            changes=[_change(change) for change in event.changes],
        )


def _change(change: FieldChange) -> FieldChangeRead:
    return FieldChangeRead(field=change.field, before=change.before, after=change.after)


class AuditPageRead(BaseModel):
    items: list[AuditEventRead]
    next_cursor: str | None = Field(
        description="Pass it back as `cursor` for the next page; absent on the last one."
    )

    @classmethod
    def of(cls, page: AuditPage) -> AuditPageRead:
        return cls(
            items=[AuditEventRead.of(event) for event in page.events],
            next_cursor=page.next_cursor,
        )


# --- Baselines (docs/adr/0047) ------------------------------------------------

#: How many entities of each kind a restoration plan names. The counts are exact
#: and unbounded; the names are the first few, because a baseline can hold twenty
#: thousand elements and an answer of that size is of no use to anyone.
PLAN_LISTED_ITEMS: Final = 20
#: A warning quotes names from the model; it is cut so one cannot be a megabyte.
PLAN_WARNING_LENGTH: Final = 300


class BaselineCreate(_Input):
    name: BaselineName
    description: BaselineDescription = ""
    package_id: BaselineScope | None = None


class BaselineRead(BaseModel):
    id: UUID
    name: str
    description: str
    created_by: str
    created_at: datetime
    element_count: int
    relationship_count: int
    box_count: int
    scope_package_id: UUID | None = Field(description=_BASELINE_SCOPE)
    scope_path: str | None = Field(description=_BASELINE_SCOPE)

    @classmethod
    def of(cls, baseline: Baseline) -> BaselineRead:
        return cls(
            id=baseline.id,
            name=baseline.name,
            description=baseline.description,
            created_by=baseline.created_by,
            created_at=baseline.created_at,
            element_count=baseline.element_count,
            relationship_count=baseline.relationship_count,
            box_count=baseline.box_count,
            scope_package_id=baseline.scope_package_id,
            scope_path=baseline.scope_path,
        )


class EntityRefRead(BaseModel):
    kind: str
    id: UUID
    label: str
    type: str

    @classmethod
    def of(cls, ref: EntityRef) -> EntityRefRead:
        return cls(kind=ref.kind, id=ref.id, label=ref.label, type=ref.type)


class ModifiedRead(EntityRefRead):
    changes: list[FieldChangeRead]

    @classmethod
    def of_modified(cls, modified: Modified) -> ModifiedRead:
        return cls(
            kind=modified.kind,
            id=modified.id,
            label=modified.label,
            type=modified.type,
            changes=[_change(change) for change in modified.changes],
        )


class BaselineDiffRead(BaseModel):
    elements_added: list[EntityRefRead]
    elements_removed: list[EntityRefRead]
    elements_modified: list[ModifiedRead]
    relationships_added: list[EntityRefRead]
    relationships_removed: list[EntityRefRead]
    relationships_modified: list[ModifiedRead]

    @classmethod
    def of(cls, diff: BaselineDiff) -> BaselineDiffRead:
        return cls(
            elements_added=[EntityRefRead.of(r) for r in diff.elements_added],
            elements_removed=[EntityRefRead.of(r) for r in diff.elements_removed],
            elements_modified=[ModifiedRead.of_modified(m) for m in diff.elements_modified],
            relationships_added=[EntityRefRead.of(r) for r in diff.relationships_added],
            relationships_removed=[EntityRefRead.of(r) for r in diff.relationships_removed],
            relationships_modified=[
                ModifiedRead.of_modified(m) for m in diff.relationships_modified
            ],
        )


class RestoreRequest(_Input):
    dry_run: bool = Field(default=True, description="Report what would change; write nothing.")
    expected_digest: PlanDigest | None = Field(
        default=None,
        description="The `digest` of the dry run you read. Required to apply (dry_run false): "
        "a model that moved since is refused with `restore_conflict`.",
    )
    keep_new: bool | None = Field(
        default=None, description="Keep what was created since; false (exact) when omitted."
    )


class RestorePlanRead(BaseModel):
    """What a restoration would do. Every figure is an exact count; the lists name
    only the first few of each kind (`PLAN_LISTED_ITEMS`)."""

    elements_to_create: int
    elements_to_update: int
    elements_to_delete: int
    relationships_to_create: int
    relationships_to_delete: int
    relationships_cascaded: int
    boxes_to_restore: int
    documents_lost: int
    boxes_lost: int
    created: list[EntityRefRead]
    updated: list[EntityRefRead]
    deleted: list[EntityRefRead]
    warning_count: int
    warnings: list[str]
    blocked_count: int
    blocked: list[EntityRefRead]
    is_blocked: bool = Field(
        description="The plan cannot be applied: a protected element blocks it, or a freeze."
    )
    kept_moved_in_count: int = Field(
        description=(
            "Scoped baseline only: the elements filed in its subtree now, absent from it, that "
            "existed before it was captured. Moved in since, not created since: they are kept, "
            "never deleted — remove them by hand if they do not belong."
        )
    )
    kept_moved_in: list[EntityRefRead] = Field(
        description="The first few of `kept_moved_in_count`, by name."
    )
    frozen_by: FrozenByRead | None = Field(
        description=(
            "The publication that freezes a package this plan writes into: the subtree, a "
            "package below it, or a package outside it (a sub-package moved out since the "
            "capture, the other end of a link, a diagram). Reopen it first. A frozen plan is "
            "blocked with `blocked_count` at 0: check `is_blocked` or `frozen_by`, not the count."
        )
    )


class RestoreRead(BaseModel):
    applied: bool
    digest: str = Field(description="Send it back as `expected_digest` to apply this very plan.")
    plan: RestorePlanRead

    @classmethod
    def of(cls, outcome: RestoreOutcome) -> RestoreRead:
        plan = outcome.plan

        def named(elements: Sequence[Element]) -> list[EntityRefRead]:
            return [
                EntityRefRead(kind="element", id=e.id, label=e.name, type=e.element_type.value)
                for e in islice(elements, PLAN_LISTED_ITEMS)
            ]

        return cls(
            applied=outcome.applied,
            digest=outcome.digest,
            plan=RestorePlanRead(
                elements_to_create=len(plan.elements_to_create),
                elements_to_update=len(plan.elements_to_update),
                elements_to_delete=len(plan.elements_to_delete),
                relationships_to_create=len(plan.relationships_to_create),
                relationships_to_delete=len(plan.relationships_to_delete),
                relationships_cascaded=plan.cascaded_relationships,
                boxes_to_restore=len(plan.boxes_to_restore),
                documents_lost=plan.documents_lost,
                boxes_lost=plan.boxes_lost,
                created=named(plan.elements_to_create),
                updated=named([u.current for u in plan.elements_to_update]),
                deleted=named(plan.elements_to_delete),
                warning_count=len(plan.warnings),
                warnings=[w[:PLAN_WARNING_LENGTH] for w in plan.warnings[:PLAN_LISTED_ITEMS]],
                blocked_count=len(plan.blocked),
                blocked=named(plan.blocked),
                is_blocked=plan.is_blocked,
                kept_moved_in_count=len(plan.kept_moved_in),
                kept_moved_in=named(plan.kept_moved_in),
                frozen_by=FrozenByRead.of(plan.frozen_by) if plan.frozen_by else None,
            ),
        )


class IssueRead(BaseModel):
    """One line of an import report. Texts are cut and cleaned: they never carry the file."""

    severity: Severity
    code: str
    message: str
    source_id: str | None
    line: int | None
    path: str | None

    @classmethod
    def of(cls, issue: Issue) -> IssueRead:
        return cls(
            severity=issue.severity,
            code=issue.code,
            message=issue.message,
            source_id=issue.source_id,
            line=issue.line,
            path=issue.path,
        )


class CountsRead(BaseModel):
    created: int
    reused: int
    rejected: int
    ignored: int


class ImportCountsRead(BaseModel):
    elements: CountsRead
    relationships: CountsRead
    packages: CountsRead
    views: CountsRead


class ImportReportRead(BaseModel):
    """What an import did, or would do: counts that are always exact, lines that may be cut."""

    dry_run: bool
    applied: bool = Field(description="True only if the transaction was committed.")
    format: ExchangeFormat
    sha256: str = Field(description="Digest of the received file: a confirmation re-sends it.")
    counts: ImportCountsRead
    issues: list[IssueRead]
    truncated: bool = Field(description="True when `issues` was cut at the report ceiling.")
    issue_count: int = Field(description="Every line the import produced, kept or not.")
    duration_ms: int = Field(description="How long the import took, in milliseconds.")

    @classmethod
    def of(cls, report: ImportReport) -> ImportReportRead:
        def counts(category: Category) -> CountsRead:
            found = report.counts[category]
            return CountsRead(
                created=found.created,
                reused=found.reused,
                rejected=found.rejected,
                ignored=found.ignored,
            )

        return cls(
            dry_run=report.dry_run,
            applied=report.applied,
            format=report.format,
            sha256=report.sha256,
            counts=ImportCountsRead(
                elements=counts(Category.ELEMENTS),
                relationships=counts(Category.RELATIONSHIPS),
                packages=counts(Category.PACKAGES),
                views=counts(Category.VIEWS),
            ),
            issues=[IssueRead.of(issue) for issue in report.issues],
            truncated=report.truncated,
            issue_count=report.issue_count,
            duration_ms=report.duration_ms,
        )


# --- Model analysis (docs/adr/0056) ---------------------------------

#: How many ids one axis may *submit*. The service refuses more than
#: `MAX_MATRIX_AXIS` with its own typed error; this only stops a runaway body.
MAX_SUBMITTED_AXIS_IDS: Final = 10 * MAX_MATRIX_AXIS


class AxisSelect(_Input):
    """What one axis of the matrix is made of. Nothing set means the whole catalogue."""

    element_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_SUBMITTED_AXIS_IDS,
        description=f"Named elements; more than {MAX_MATRIX_AXIS} is refused.",
    )
    element_types: list[ElementType] = Field(default_factory=list)
    layers: list[Layer] = Field(default_factory=list)
    search: Search | None = None
    package_id: UUID | None = Field(
        default=None, description="A package, sub-packages included. Not with `query_id`."
    )
    query_id: UUID | None = Field(
        default=None, description="A saved query, evaluated now. Not with `package_id`."
    )

    def selection(self) -> AxisSelection:
        return AxisSelection(
            element_ids=tuple(self.element_ids),
            element_types=tuple(self.element_types),
            layers=tuple(self.layers),
            search=self.search,
            package_id=self.package_id,
            query_id=self.query_id,
        )


class MatrixQuery(_Input):
    """Both axes. A POST only because they travel in a body: nothing is written."""

    rows: AxisSelect
    cols: AxisSelect


class ElementBrief(BaseModel):
    """An element abridged to what a header needs."""

    id: UUID
    name: str
    element_type: ElementType
    layer: Layer

    @classmethod
    def of(cls, element: Element) -> ElementBrief:
        return cls(
            id=element.id,
            name=element.name,
            element_type=element.element_type,
            layer=element.element_type.layer,
        )


class MatrixCellRead(BaseModel):
    """A cell holding at least one link: row = source, column = target."""

    source_id: UUID
    target_id: UUID
    links: list[RelationshipRead]


class BlockedCellRead(BaseModel):
    source_id: UUID
    target_id: UUID


class MatrixRead(BaseModel):
    """The grid: two axes and the cells that hold links."""

    rows: list[ElementBrief]
    cols: list[ElementBrief]
    rows_total: int
    cols_total: int
    truncated: bool
    cells: list[MatrixCellRead]
    blocked: list[BlockedCellRead]

    @classmethod
    def of(cls, matrix: Matrix) -> MatrixRead:
        return cls(
            rows=[ElementBrief.of(element) for element in matrix.rows.elements],
            cols=[ElementBrief.of(element) for element in matrix.cols.elements],
            rows_total=matrix.rows.total,
            cols_total=matrix.cols.total,
            truncated=matrix.rows.truncated or matrix.cols.truncated,
            cells=[
                MatrixCellRead(
                    source_id=cell.source_id,
                    target_id=cell.target_id,
                    links=[RelationshipRead.of(link) for link in cell.links],
                )
                for cell in matrix.cells
            ],
            blocked=[
                BlockedCellRead(source_id=source, target_id=target)
                for source, target in matrix.blocked
            ],
        )


class MatrixCellDetailRead(BaseModel):
    """One ordered pair: its links, and the relationships ArchiMate would still allow."""

    source_id: UUID
    target_id: UUID
    links: list[RelationshipRead]
    allowed: list[RelationshipType]

    @classmethod
    def of(cls, cell: MatrixCell) -> MatrixCellDetailRead:
        return cls(
            source_id=cell.source_id,
            target_id=cell.target_id,
            links=[RelationshipRead.of(link) for link in cell.links],
            allowed=list(cell.allowed),
        )


# --- Quality checks (docs/adr/0057) ---------------------------------

FindingsLimit = Annotated[int, Field(ge=1, le=MAX_FINDINGS)]
Cursor = Annotated[int, Field(ge=0, description="Where the previous page stopped.")]


def fix_hint_of(finding: Finding) -> str:
    """An application link to where the finding is fixed — a route, never code."""
    if finding.rule is RuleCode.INCONSISTENT_RELATIONSHIP:
        return f"/analyse/voisinage?element={finding.element_id}"
    if finding.rule is RuleCode.OUTSIDE_VIEWPOINT and finding.related_id is not None:
        return f"/diagrammes?diagram={finding.related_id}"
    return f"/elements?element={finding.element_id}"


class FindingRead(BaseModel):
    rule: RuleCode
    severity: Severity
    element_id: UUID
    element_name: str
    related_id: UUID | None
    related_name: str | None
    message: str
    fix_hint: str

    @classmethod
    def of(cls, finding: Finding) -> FindingRead:
        return cls(
            rule=finding.rule,
            severity=finding.severity,
            element_id=finding.element_id,
            element_name=finding.element_name,
            related_id=finding.related_id,
            related_name=finding.related_name,
            message=finding.message,
            fix_hint=fix_hint_of(finding),
        )


class RuleCountRead(BaseModel):
    rule: RuleCode
    severity: Severity
    count: int


class QualityReportRead(BaseModel):
    """One page of findings, with the counts of the whole run."""

    total: int = Field(description="Findings of the whole run, before any filter.")
    counts: list[RuleCountRead]
    findings: list[FindingRead]
    next_cursor: int | None
    partial: bool = Field(
        description="True when a rule stopped at its budget: a short list proves little."
    )

    @classmethod
    def of(cls, page: QualityPage) -> QualityReportRead:
        return cls(
            total=len(page.report.findings),
            counts=[
                RuleCountRead(rule=c.rule, severity=c.severity, count=c.count)
                for c in page.report.counts
            ],
            findings=[FindingRead.of(finding) for finding in page.findings],
            next_cursor=page.next_cursor,
            partial=page.report.partial,
        )


# --- Aggregates and heat maps (docs/adr/0058) -------------------------

DimensionParam = Annotated[
    str,
    Field(
        pattern=DIMENSION_PATTERN,
        description="`element_type`, `layer`, or `property:<key>` for an attribute of the element.",
    ),
]


class BucketRead(BaseModel):
    """One group. `key` is a value, or `__unset__` / `__invalid__` for a property dimension."""

    key: str
    count: int
    value: float | None = Field(
        description="The metric over the bucket; null if nothing was readable."
    )
    level: int | None = Field(description="0 (lowest) to 4, decided by the server; null if none.")


class AggregateRead(BaseModel):
    by: str
    metric: Metric
    property_key: str | None
    total: int
    unreadable: int = Field(description="Elements whose property is present but not a number.")
    truncated: bool = Field(description=f"True when more than {MAX_BUCKETS} buckets were cut.")
    buckets: list[BucketRead]

    @classmethod
    def of(cls, aggregate: Aggregate) -> AggregateRead:
        return cls(
            by=str(aggregate.dimensions[0]),
            metric=aggregate.metric,
            property_key=aggregate.property_key,
            total=aggregate.total,
            unreadable=aggregate.unreadable,
            truncated=aggregate.truncated,
            buckets=[
                BucketRead(key=b.keys[0], count=b.count, value=b.value, level=b.level)
                for b in aggregate.buckets
            ],
        )


class HeatCellRead(BaseModel):
    row: str
    col: str
    count: int
    value: float | None
    level: int | None


class HeatmapRead(BaseModel):
    rows_by: str
    cols_by: str
    rows: list[str] = Field(description="Row keys, in the order the dimension reads.")
    cols: list[str]
    metric: Metric
    property_key: str | None
    total: int
    unreadable: int
    truncated: bool
    cells: list[HeatCellRead]

    @classmethod
    def of(cls, aggregate: Aggregate) -> HeatmapRead:
        return cls(
            rows_by=str(aggregate.dimensions[0]),
            cols_by=str(aggregate.dimensions[1]),
            rows=list(aggregate.axis_keys(0)),
            cols=list(aggregate.axis_keys(1)),
            metric=aggregate.metric,
            property_key=aggregate.property_key,
            total=aggregate.total,
            unreadable=aggregate.unreadable,
            truncated=aggregate.truncated,
            cells=[
                HeatCellRead(
                    row=b.keys[0], col=b.keys[1], count=b.count, value=b.value, level=b.level
                )
                for b in aggregate.buckets
            ],
        )


# --- Time: plateaus, the gap between two, the roadmap (docs/adr/0061) -------------


class PlateauRead(BaseModel):
    """A plateau, with when it is reached and what it contains."""

    id: UUID
    name: str
    valid_from: date | None = Field(description="When this state is reached; none: undated.")
    valid_until: date | None
    member_count: int = Field(description="Elements it composes or aggregates, counted once.")

    @classmethod
    def of(cls, summary: PlateauSummary) -> PlateauRead:
        return cls(
            id=summary.element.id,
            name=summary.element.name,
            valid_from=summary.lifespan.start,
            valid_until=summary.lifespan.end,
            member_count=summary.member_count,
        )


class PlateauGapRead(BaseModel):
    """What changes between plateau `a` and plateau `b`, and the gaps already drawn."""

    a: ElementRead
    b: ElementRead
    only_in_a: list[ElementRead] = Field(description="What leaves: in `a`, not in `b`.")
    only_in_b: list[ElementRead] = Field(description="What arrives: in `b`, not in `a`.")
    common: list[ElementRead]
    gaps: list[ElementRead] = Field(description="The gap elements already associated to both.")
    gaps_truncated: bool = Field(
        description="More gaps are drawn than listed: `gaps` holds the first 100 by name."
    )

    @classmethod
    def of(cls, comparison: PlateauComparison, *, freezes: Freezes) -> PlateauGapRead:
        def read(element: Element) -> ElementRead:
            return ElementRead.of(element, freezes=freezes)

        return cls(
            a=read(comparison.a),
            b=read(comparison.b),
            only_in_a=[read(e) for e in comparison.diff.only_in_a],
            only_in_b=[read(e) for e in comparison.diff.only_in_b],
            common=[read(e) for e in comparison.diff.common],
            gaps=[read(e) for e in comparison.gaps],
            gaps_truncated=comparison.gaps_truncated,
        )


class GapCreate(BaseModel):
    """Draw the gap between two plateaus."""

    model_config = ConfigDict(extra="forbid")

    a: UUID
    b: UUID
    name: Name | None = Field(default=None, description="Default: « Écart <a> → <b> ».")


class RoadmapItemRead(BaseModel):
    id: UUID
    name: str
    element_type: ElementType
    valid_from: date | None
    valid_until: date | None
    dated: bool = Field(description="False: listed apart, in the undated band.")
    plateau_ids: list[UUID] = Field(description="The plateaus of the roadmap that contain it.")


class RoadmapEdgeRead(BaseModel):
    source_id: UUID
    target_id: UUID
    relationship_type: RelationshipType


class RoadmapRead(BaseModel):
    """Plateaus, work packages and deliverables with their dates, and the links between them."""

    items: list[RoadmapItemRead]
    edges: list[RoadmapEdgeRead]
    window_from: date | None = Field(description="Asked for, else the first date of the data.")
    window_to: date | None
    window_truncated: bool = Field(
        description="The default window was cut to 20 years: dated items outside it are not drawn."
    )
    data_from: date | None = Field(description="The earliest date of the data, drawn or not.")
    data_to: date | None = Field(description="The latest date of the data, drawn or not.")

    @classmethod
    def of(cls, roadmap: Roadmap) -> RoadmapRead:
        return cls(
            items=[
                RoadmapItemRead(
                    id=item.element.id,
                    name=item.element.name,
                    element_type=item.element.element_type,
                    valid_from=item.lifespan.start,
                    valid_until=item.lifespan.end,
                    dated=item.lifespan.is_dated,
                    plateau_ids=list(item.plateau_ids),
                )
                for item in roadmap.items
            ],
            edges=[
                RoadmapEdgeRead(
                    source_id=e.source_id,
                    target_id=e.target_id,
                    relationship_type=e.relationship_type,
                )
                for e in roadmap.edges
            ],
            window_from=roadmap.window_from,
            window_to=roadmap.window_to,
            window_truncated=roadmap.window_truncated,
            data_from=roadmap.data_from,
            data_to=roadmap.data_to,
        )


# --- External references (docs/adr/0073) ------------------------------------
# The bounds are declared once, here, and imported by `mcp/server.py`.
#: What a caller writes to name an object: an identifier or an address, never a host to call.
ExternalReferenceText = Annotated[str, Field(min_length=1, max_length=MAX_REFERENCE_LENGTH)]
ExternalTargetName = Annotated[
    str, Field(pattern=f"^{TARGET_NAME_PATTERN}$", max_length=MAX_TARGET_LENGTH)
]
IssueScope = Annotated[str, Field(min_length=3, max_length=140)]
IssueTitle = Annotated[str, Field(min_length=1, max_length=MAX_ISSUE_TITLE_LENGTH)]
IssueBody = Annotated[str, Field(max_length=MAX_ISSUE_BODY_LENGTH)]
StaleLimit = Annotated[int, Field(ge=1, le=MAX_STALE_PAGE)]


class ExternalReferenceCreate(_Input):
    kind: ExternalKind = Field(description="`url` is a link shown as written and never called.")
    reference: ExternalReferenceText = Field(
        description="An identifier (`owner/repo#12` for an issue, `owner/repo` for a "
        "`github_repository`, `PROJ-1`, a page number, `INC0012345`) or "
        "the address of that object on the target's site. The server never calls an address "
        "you give: it asks the named target, which the deployment configured."
    )
    target: ExternalTargetName | None = Field(
        default=None,
        description="The configured target to ask; optional if one active target serves the kind.",
    )


class ExternalIssueOpen(_Input):
    target: ExternalTargetName
    scope: IssueScope = Field(description="Where to open it, e.g. `owner/repo`.")
    title: IssueTitle
    body: IssueBody = ""
    dry_run: Annotated[bool, Strict()] = Field(
        default=True,
        description="True by default: shows what would be sent and sends nothing. "
        "Pass false to open the ticket, once.",
    )


class ExternalTargetRead(BaseModel):
    """A declared target by name and kind — never its address, scope, account or token."""

    name: str
    kind: ExternalKind
    active: bool = Field(description="Configured and reachable at boot.")
    writable: bool = Field(description="Whether tickets may be opened here.")

    @classmethod
    def of(cls, target: TargetStatus) -> ExternalTargetRead:
        return cls(
            name=target.name, kind=target.kind, active=target.active, writable=target.writable
        )


class ExternalReferenceRead(BaseModel):
    id: UUID
    element_id: UUID
    kind: ExternalKind
    target: str
    external_id: str
    url: str = Field(description="Built by the server; a free link keeps what was written.")
    title: str = Field(description="A third party's text, cached: render it as text.")
    status: ExternalStatus
    synced_at: datetime | None
    created_by: str
    created_at: datetime
    stale: bool = Field(description="The cache is older than 24 hours (or was never filled).")

    @classmethod
    def of(cls, view: ExternalView) -> ExternalReferenceRead:
        ref = view.reference
        return cls(
            id=ref.id,
            element_id=ref.element_id,
            kind=ref.kind,
            target=ref.target,
            external_id=ref.external_id,
            url=ref.url,
            title=ref.title,
            status=ref.status,
            synced_at=ref.synced_at,
            created_by=ref.created_by,
            created_at=ref.created_at,
            stale=view.stale,
        )


class ExternalIssueRead(BaseModel):
    dry_run: bool
    target: str
    scope: str
    title: str
    body: str
    reference: ExternalReferenceRead | None = Field(description="The link, once opened.")

    @classmethod
    def of(cls, plan: IssuePlan) -> ExternalIssueRead:
        return cls(
            dry_run=plan.dry_run,
            target=plan.target,
            scope=plan.scope,
            title=plan.title,
            body=plan.body,
            reference=ExternalReferenceRead.of(plan.view) if plan.view else None,
        )


# --- Profiles and stereotypes (docs/adr/0070) --------------

#: The size of a profile document an import accepts.
MAX_PROFILE_DOCUMENT_BYTES: Final = 256 * 1024
_ProfileName = Annotated[str, Field(min_length=1, max_length=MAX_NAME_LENGTH)]


class StereotypePropertySchema(_Input):
    """One declared property. Every field is required: no default, no `-Input` twin."""

    key: Annotated[str, Field(min_length=1, max_length=63)]
    label: Annotated[str, Field(min_length=1, max_length=100)]
    required: bool
    kind: PropertyKind
    allowed_values: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=500)]], Field(max_length=50)
    ]
    template: Annotated[str, Field(max_length=MAX_TEMPLATE_LENGTH)] | None
    help: Annotated[str, Field(max_length=300)]

    @classmethod
    def of(cls, prop: StereotypeProperty) -> StereotypePropertySchema:
        return cls(
            key=prop.key,
            label=prop.label,
            required=prop.required,
            kind=prop.kind,
            allowed_values=list(prop.allowed_values),
            template=prop.template,
            help=prop.help,
        )

    def declared(self) -> StereotypeProperty:
        return StereotypeProperty(
            key=self.key,
            label=self.label,
            required=self.required,
            kind=self.kind,
            allowed_values=tuple(self.allowed_values),
            template=self.template,
            help=self.help,
        )


class StereotypeWrite(_Input):
    name: _ProfileName
    base_type: ElementType
    colour: Colour | None
    icon_key: IconKey
    properties: Annotated[
        list[StereotypePropertySchema], Field(max_length=MAX_PROPERTIES_PER_STEREOTYPE)
    ]


class StereotypeRead(BaseModel):
    id: UUID
    profile_id: UUID
    name: str
    base_type: ElementType
    colour: str | None
    icon_key: IconKey
    properties: list[StereotypePropertySchema]

    @classmethod
    def of(cls, stereotype: Stereotype) -> StereotypeRead:
        return cls(
            id=stereotype.id,
            profile_id=stereotype.profile_id,
            name=stereotype.name,
            base_type=stereotype.base_type,
            colour=stereotype.colour,
            icon_key=stereotype.icon_key,
            properties=[StereotypePropertySchema.of(p) for p in stereotype.properties],
        )


class ProfileCreate(_Input):
    name: _ProfileName
    description: Description = ""


class ProfileUpdate(_Input):
    name: _ProfileName | None = None
    description: Description | None = None


class ProfileRead(BaseModel):
    id: UUID
    name: str
    description: str
    created_at: datetime
    updated_at: datetime
    stereotypes: list[StereotypeRead]

    @classmethod
    def of(cls, profile: Profile) -> ProfileRead:
        return cls(
            id=profile.id,
            name=profile.name,
            description=profile.description,
            created_at=profile.created_at,
            updated_at=profile.updated_at,
            stereotypes=[StereotypeRead.of(s) for s in profile.stereotypes],
        )


class ProfileDocument(_Input):
    """A profile as a portable document: no ids, no dates, a version."""

    profile_format: Literal[1]
    name: _ProfileName
    description: Description
    stereotypes: Annotated[list[StereotypeWrite], Field(max_length=MAX_STEREOTYPES_PER_PROFILE)]


class ElementStereotypesSet(_Input):
    """The whole set of stereotypes an element carries: it replaces the previous one."""

    stereotype_ids: Annotated[list[UUID], Field(max_length=20)]


# --- Diagram templates (docs/adr/0072) -----------------------------------------
# A body is a typed skeleton with no element in it. Every field is required
# (nullable where it may be empty): the same models serve the request and the
# answer, so no `-Input`/`-Output` twin.

TemplateKey = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")]


class TemplateSlotSchema(_Input):
    key: TemplateKey
    element_type: ElementType
    label: Annotated[str, Field(min_length=1, max_length=100)]
    x: Coordinate
    y: Coordinate
    width: BoxSize
    height: BoxSize
    stereotype: Annotated[str, Field(min_length=1, max_length=100)] | None
    parent_key: TemplateKey | None


class TemplateGroupSchema(_Input):
    key: TemplateKey
    text: ObjectText
    x: Coordinate
    y: Coordinate
    width: BoxSize
    height: BoxSize
    colour: Colour | None
    parent_key: TemplateKey | None


class TemplateNoteSchema(_Input):
    key: TemplateKey
    text: ObjectText
    x: Coordinate
    y: Coordinate
    width: BoxSize
    height: BoxSize
    colour: Colour | None
    parent_key: TemplateKey | None
    anchor_key: TemplateKey | None


class TemplateLinkSchema(_Input):
    source_key: TemplateKey
    target_key: TemplateKey
    relationship_type: RelationshipType


class TemplateBodySchema(_Input):
    version: Literal[1]
    slots: Annotated[list[TemplateSlotSchema], Field(max_length=MAX_SLOTS)]
    groups: Annotated[list[TemplateGroupSchema], Field(max_length=MAX_TEMPLATE_OBJECTS)]
    notes: Annotated[list[TemplateNoteSchema], Field(max_length=MAX_TEMPLATE_OBJECTS)]
    links: Annotated[list[TemplateLinkSchema], Field(max_length=MAX_TEMPLATE_LINKS)]

    @classmethod
    def of(cls, template: DiagramTemplate) -> TemplateBodySchema:
        return cls.model_validate(body_to_json(template.body))

    def raw(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class DiagramTemplateCreate(_Input):
    name: Name
    description: Description = ""
    body: TemplateBodySchema


class DiagramTemplateUpdate(_Input):
    name: Name | None = None
    description: Description | None = None
    body: TemplateBodySchema | None = None


class DiagramTemplateRead(BaseModel):
    id: UUID
    name: str
    description: str
    body: TemplateBodySchema
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, template: DiagramTemplate) -> DiagramTemplateRead:
        return cls(
            id=template.id,
            name=template.name,
            description=template.description,
            body=TemplateBodySchema.of(template),
            created_at=template.created_at,
            updated_at=template.updated_at,
        )


class DiagramTemplateSummaryRead(BaseModel):
    id: UUID
    name: str
    description: str
    slot_count: int
    group_count: int
    note_count: int
    link_count: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, template: DiagramTemplate) -> DiagramTemplateSummaryRead:
        body = template.body
        return cls(
            id=template.id,
            name=template.name,
            description=template.description,
            slot_count=len(body.slots),
            group_count=len(body.groups),
            note_count=len(body.notes),
            link_count=len(body.links),
            created_at=template.created_at,
            updated_at=template.updated_at,
        )


class CreateElementSchema(_Input):
    name: Name


class InstantiateBinding(_Input):
    """What fills one slot: an existing element, one to create, or neither (slot left out)."""

    slot_key: TemplateKey
    element_id: UUID | None
    create: CreateElementSchema | None

    def placed(self) -> Binding:
        return Binding(
            slot_key=self.slot_key,
            element_id=self.element_id,
            create_name=self.create.name if self.create else None,
        )


#: One binding per slot at most: shared by the HTTP body and the MCP tool.
InstantiateBindings = Annotated[list[InstantiateBinding], Field(max_length=MAX_SLOTS)]


class InstantiateRequest(_Input):
    name: Name
    bindings: InstantiateBindings
    viewpoint: ViewpointId | None = Field(default=None, description=_VIEWPOINT)
    # Off unless asked for: a template's links are what its author drew, not facts nobody decided.
    create_relationships: bool = False


class AsTemplateRequest(_Input):
    name: Name
    description: Description = ""


# --- Reports (docs/adr/0062) -------------------------------------------------

#: A built-in template's id: a slug. Declared once; the MCP tools import it.
ReportTemplateId = Annotated[
    str,
    Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
        description="A template id from GET /report-templates.",
    ),
]


class ReportSubjectBody(_Input):
    """What the report is about: a kind and the id of one object of that kind."""

    kind: SubjectKind
    id: UUID


class ReportCreate(_Input):
    template: ReportTemplateId
    subject: ReportSubjectBody
    format: ReportFormat
    deliverable: ReportDeliverableBody | None = Field(
        default=None,
        description=(
            "Also make the report the template's TOGAF deliverable on the engagement it is "
            "about (docs/adr/0089): the file is stored first, then the element is linked."
        ),
    )

    def target(self) -> DeliverableTarget | None:
        if self.deliverable is None:
            return None
        return DeliverableTarget(self.deliverable.element_id, self.deliverable.expected_revision)

    def request(self) -> ReportRequest:
        return ReportRequest(
            template_id=self.template,
            subject=ReportSubject(kind=self.subject.kind, id=self.subject.id),
            format=self.format,
        )


class ReportTemplateRead(BaseModel):
    id: str
    version: int
    title: str
    subjects: list[SubjectKind] = Field(description="The kinds of subject the template takes.")
    formats: list[ReportFormat] = Field(description="The formats this deployment can produce.")
    family: TemplateFamily = Field(
        description="`togaf` for a TOGAF deliverable (docs/adr/0088), `general` otherwise."
    )
    deliverable_kind: DeliverableKind | None = Field(
        description="The TOGAF deliverable the template produces; null for a general one."
    )

    @classmethod
    def of(cls, template: ReportTemplate, formats: Sequence[ReportFormat]) -> ReportTemplateRead:
        return cls(
            id=template.id,
            version=template.version,
            title=template.title,
            subjects=sorted(template.subjects),
            formats=list(formats),
            family=template.family,
            deliverable_kind=template.deliverable_kind,
        )


# --- Requirements and their traceability (docs/adr/0067) ---

#: A status or a priority to narrow the coverage to. Which values exist is
#: `domain/requirements.py`'s decision and the domain refuses the others; this
#: only stops a runaway argument, for both adapters.
CoverageFilter = Annotated[
    str,
    Field(
        min_length=1,
        max_length=32,
        description="A value of the vocabulary, or `unset` for requirements that have none.",
    ),
]


class TraceElementRead(BaseModel):
    """An element on the other end of a realization of a requirement."""

    id: UUID
    element_type: ElementType
    name: str
    result: str | None = Field(
        description="For a test, the result it records (`passed`, `failed`…); absent otherwise."
    )

    @classmethod
    def of(cls, element: Element) -> TraceElementRead:
        return cls(
            id=element.id,
            element_type=element.element_type,
            name=element.name,
            result=element.properties.get(RESULT_PROPERTY),
        )


class RequirementTraceRead(BaseModel):
    """One requirement, what realizes it, what tests it, and what is missing."""

    id: UUID
    element_type: ElementType
    name: str
    identifier: str = Field(description="The readable identifier, empty when none is recorded.")
    status: str
    priority: str
    gap: Gap
    verification: Verification = Field(
        description="`verified` only if a test passed and none failed; `failing`; or `unverified`."
    )
    designed_by: list[TraceElementRead]
    tested_by: list[TraceElementRead]

    @classmethod
    def of(cls, trace: RequirementTrace) -> RequirementTraceRead:
        return cls(
            id=trace.requirement.id,
            element_type=trace.requirement.element_type,
            name=trace.requirement.name,
            identifier=trace.identifier,
            status=trace.status,
            priority=trace.priority,
            gap=trace.gap,
            verification=trace.verification,
            designed_by=[TraceElementRead.of(element) for element in trace.designed_by],
            tested_by=[TraceElementRead.of(element) for element in trace.tested_by],
        )


class CoverageRead(BaseModel):
    """The coverage of the requirements asked about.

    The rates are over the *active* requirements (a rejected one needs neither
    a design nor a test) and are `null` when there is none: a rate over nothing
    is not 100 %.
    """

    total: int
    active: int
    designed: int
    verified: int = Field(description="Active requirements with a passing test and no failing one.")
    failing: int = Field(description="Active requirements with at least one failing test.")
    unverified: int = Field(description="Active requirements with no passing test (none, not run).")
    design_rate: float | None
    verification_rate: float | None
    by_status: dict[str, int]
    by_priority: dict[str, int]
    requirements: list[RequirementTraceRead]

    @classmethod
    def of(cls, coverage: Coverage) -> CoverageRead:
        return cls(
            total=coverage.total,
            active=coverage.active,
            designed=coverage.designed,
            verified=coverage.verified,
            failing=coverage.failing,
            unverified=coverage.unverified,
            design_rate=coverage.design_rate,
            verification_rate=coverage.verification_rate,
            by_status=coverage.by_status,
            by_priority=coverage.by_priority,
            requirements=[RequirementTraceRead.of(trace) for trace in coverage.traces],
        )


# --- ADM engagements (docs/adr/0083, 0084) --------------------------------------------------
# The bounds are the domain's, imported, so the schema, the MCP tools and `domain/adm.py`
# refuse the same values. The board is computed by the server: the SPA draws one button per
# entry of `actions` and decides nothing.

EngagementName = Annotated[str, Field(min_length=1, max_length=MAX_ENGAGEMENT_NAME)]
EngagementDescription = Annotated[str, Field(max_length=MAX_ENGAGEMENT_DESCRIPTION)]
PhaseNote = Annotated[
    str,
    Field(max_length=MAX_PHASE_NOTE, description="Why, in a sentence; kept, never logged."),
]
WaiverReason = Annotated[
    str,
    Field(
        min_length=1,
        max_length=MAX_WAIVER_REASON,
        description="Why this deliverable is not needed: required, kept, never logged.",
    ),
]
EngagementRevision = Annotated[
    int,
    Field(
        ge=1,
        le=2**62,
        description="The `revision` of the engagement as you read it: a newer one is a 409.",
    ),
]
MemberIds = Annotated[list[UUID], Field(max_length=MAX_ENGAGEMENT_MEMBERS)]


class ReportDeliverableBody(_Input):
    """The element that evidences the report's deliverable, and the engagement's revision read."""

    element_id: UUID = Field(
        description="A `deliverable` element (a `contract` for the architecture contract)."
    )
    expected_revision: EngagementRevision


class EngagementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: EngagementName
    description: EngagementDescription = ""
    scope_package_id: UUID = Field(description="The package whose subtree is the scope.")
    work_package_id: UUID | None = Field(
        default=None, description="A `work_package` element that puts it on the roadmap."
    )


class EngagementUpdate(BaseModel):
    """An omitted field is kept; `clear_work_package` detaches the work package."""

    model_config = ConfigDict(extra="forbid")

    expected_revision: EngagementRevision
    name: EngagementName | None = None
    description: EngagementDescription | None = None
    scope_package_id: UUID | None = None
    work_package_id: UUID | None = None
    clear_work_package: bool = False


class EngagementTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: EngagementAction
    expected_revision: EngagementRevision


class PhaseTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: PhaseAction
    expected_revision: EngagementRevision
    note: PhaseNote = ""


class MembersReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    element_ids: MemberIds
    expected_revision: EngagementRevision


class DeliverableLink(BaseModel):
    """An element that evidences the deliverable, or the reason it is waived — one of the two."""

    model_config = ConfigDict(extra="forbid")

    kind: DeliverableKind
    element_id: UUID | None = None
    waived_reason: WaiverReason | None = None
    expected_revision: EngagementRevision

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.element_id is None) == (self.waived_reason is None):
            msg = "give either element_id or waived_reason, not both and not neither"
            raise ValueError(msg)
        return self


class PhaseOfferRead(BaseModel):
    action: PhaseAction
    needs_approver: bool = Field(description="Whether the gesture is `ea-approver`'s.")


class EngagementOfferRead(BaseModel):
    action: EngagementAction
    needs_approver: bool = Field(description="Whether the gesture is `ea-approver`'s.")


class PhaseRunRead(BaseModel):
    id: UUID
    iteration: int
    state: RunState
    started_at: datetime
    ended_at: datetime | None
    note: str
    by_sub: str

    @classmethod
    def of(cls, run: PhaseRun) -> PhaseRunRead:
        return cls(
            id=run.id,
            iteration=run.iteration,
            state=run.state,
            started_at=run.started_at,
            ended_at=run.ended_at,
            note=run.note,
            by_sub=run.by_sub,
        )


class PhaseRead(BaseModel):
    phase: Phase
    state: PhaseState
    iteration: int = Field(description="The current iteration; 0 when never started.")
    runs: list[PhaseRunRead]
    actions: list[PhaseOfferRead]
    missing: list[DeliverableKind] = Field(
        description="What completing it still waits for: linked, approved or waived."
    )
    out_of_order: bool = Field(description="Started before an earlier phase: advice, not a lock.")

    @classmethod
    def of(cls, row: PhaseRow) -> PhaseRead:
        return cls(
            phase=row.phase,
            state=row.state,
            iteration=row.iteration,
            runs=[PhaseRunRead.of(run) for run in row.runs],
            actions=[PhaseOfferRead(action=a, needs_approver=b) for a, b in row.actions],
            missing=list(row.missing),
            out_of_order=row.out_of_order,
        )


class DeliverableRead(BaseModel):
    id: UUID
    kind: DeliverableKind
    element_id: UUID | None
    element_name: str | None
    element_type: ElementType | None
    state: DeliverableState
    waived_reason: str | None
    created_at: datetime

    @classmethod
    def of(cls, deliverable: Deliverable) -> DeliverableRead:
        return cls(
            id=deliverable.id,
            kind=deliverable.kind,
            element_id=deliverable.element_id,
            element_name=deliverable.element_name,
            element_type=deliverable.element_type,
            state=deliverable_state(deliverable),
            waived_reason=deliverable.waived_reason,
            created_at=deliverable.created_at,
        )


class KindStateRead(BaseModel):
    kind: DeliverableKind
    state: DeliverableState
    actions: list[DeliverableAction] = Field(
        description="What may be done on it now: link an element, waive it — or nothing."
    )


class MemberRead(BaseModel):
    element_id: UUID
    name: str


class EngagementSummaryRead(BaseModel):
    id: UUID
    name: str
    status: EngagementStatus
    scope_package_id: UUID
    updated_at: datetime
    in_progress: list[Phase]

    @classmethod
    def of(cls, summary: EngagementSummary) -> EngagementSummaryRead:
        return cls(
            id=summary.id,
            name=summary.name,
            status=summary.status,
            scope_package_id=summary.scope_package_id,
            updated_at=summary.updated_at,
            in_progress=list(summary.in_progress),
        )


class EngagementPage(BaseModel):
    items: list[EngagementSummaryRead]
    total: int
    limit: int
    offset: int


class EngagementRead(BaseModel):
    """The board of one engagement: every phase, every deliverable, who and which principles."""

    id: UUID
    name: str
    description: str
    status: EngagementStatus
    scope_package_id: UUID
    scope_path: str
    scope_frozen_by: FrozenByRead | None = Field(
        description="The publication that freezes the scope, if any: the engagement still moves."
    )
    work_package_id: UUID | None
    revision: int
    created_at: datetime
    updated_at: datetime
    created_by_sub: str
    closed_at: datetime | None
    actions: list[EngagementOfferRead]
    phases: list[PhaseRead]
    kinds: list[KindStateRead]
    deliverables: list[DeliverableRead]
    stakeholders: list[MemberRead]
    principles: list[MemberRead]

    @classmethod
    def of(cls, view: EngagementView) -> EngagementRead:
        state = view.state
        engagement = state.engagement

        def members(role: MemberRole) -> list[MemberRead]:
            return [
                MemberRead(element_id=m.element_id, name=m.name)
                for m in state.members
                if m.role is role
            ]

        return cls(
            id=engagement.id,
            name=engagement.name,
            description=engagement.description,
            status=engagement.status,
            scope_package_id=engagement.scope_package_id,
            scope_path=view.scope_path,
            scope_frozen_by=FrozenByRead.of(view.scope_frozen_by) if view.scope_frozen_by else None,
            work_package_id=engagement.work_package_id,
            revision=engagement.revision,
            created_at=engagement.created_at,
            updated_at=engagement.updated_at,
            created_by_sub=engagement.created_by_sub,
            closed_at=engagement.closed_at,
            actions=[
                EngagementOfferRead(action=a, needs_approver=b) for a, b in view.board.actions
            ],
            phases=[PhaseRead.of(row) for row in view.phases],
            kinds=[
                KindStateRead(kind=row.kind, state=row.state, actions=list(row.actions))
                for row in view.kinds
            ],
            deliverables=[DeliverableRead.of(d) for d in state.deliverables],
            stakeholders=members(MemberRole.STAKEHOLDER),
            principles=members(MemberRole.PRINCIPLE),
        )


class AdmPhaseRead(BaseModel):
    phase: Phase
    on_cycle: bool = Field(description="False for Requirements Management, at the centre.")


class AdmDeliverableRead(BaseModel):
    kind: DeliverableKind
    source: DeliverableSource
    evidence_types: list[ElementType]


class AdmExpectationRead(BaseModel):
    phase: Phase
    kind: DeliverableKind
    minimum: Minimum


class AdmMemberTypeRead(BaseModel):
    role: MemberRole
    element_type: ElementType


class AdmCatalogueRead(BaseModel):
    """The method itself, as `domain/adm.py` holds it: the SPA keeps no copy."""

    phases: list[AdmPhaseRead]
    deliverables: list[AdmDeliverableRead]
    expectations: list[AdmExpectationRead]
    member_types: list[AdmMemberTypeRead]

    @classmethod
    def read(cls) -> AdmCatalogueRead:
        return cls(
            phases=[AdmPhaseRead(phase=p, on_cycle=p in PHASE_ORDER) for p in Phase],
            deliverables=[
                AdmDeliverableRead(
                    kind=k,
                    source=k.source,
                    evidence_types=sorted(EVIDENCE_TYPES[k], key=lambda t: t.value),
                )
                for k in DeliverableKind
            ],
            expectations=[
                AdmExpectationRead(phase=e.phase, kind=e.kind, minimum=e.minimum)
                for e in EXPECTATIONS
            ],
            member_types=[
                AdmMemberTypeRead(role=role, element_type=t) for role, t in MEMBER_TYPES.items()
            ],
        )


# --- The radar, the capability map, the TIME portfolio (docs/adr/0085) ---------------------


class UnreadableRead(BaseModel):
    """An element carrying a key of the reading whose value does not read."""

    element_id: UUID
    name: str
    keys: list[str] = Field(description="The keys whose value is not in the vocabulary.")

    @classmethod
    def of(cls, unreadable: Unreadable) -> UnreadableRead:
        return cls(
            element_id=unreadable.element_id, name=unreadable.name, keys=list(unreadable.keys)
        )


class RadarSectorRead(BaseModel):
    key: str = Field(
        description="Qualified by its kind: `type:<element type>` or `category:<case folded>`."
    )
    kind: SectorKind
    name: str = Field(description="The element type, or the category as first written.")


class RadarBlipRead(BaseModel):
    element_id: UUID
    name: str
    element_type: ElementType
    status: str
    ring: int = Field(description="The rank of the status in `rings`: 0 is the innermost.")
    sector: str = Field(description="The `key` of the sector it sits in.")
    level: int = Field(description="0 to 4, decided by the server.")

    @classmethod
    def of(cls, blip: Blip) -> RadarBlipRead:
        return cls(
            element_id=blip.element_id,
            name=blip.name,
            element_type=blip.element_type,
            status=blip.status,
            ring=blip.ring,
            sector=blip.sector,
            level=blip.level,
        )


class RadarRead(BaseModel):
    """The technology standards on rings of their `standard_status`, by sector."""

    rings: list[str] = Field(description="The statuses, innermost first.")
    sectors: list[RadarSectorRead]
    blips: list[RadarBlipRead] = Field(description=f"At most {MAX_RADAR_BLIPS}; never cut.")
    total: int = Field(description="Technology elements read, with or without a status.")
    unclassified: int = Field(description="Technology elements with no status.")
    unreadable: list[UnreadableRead]

    @classmethod
    def of(cls, radar: Radar) -> RadarRead:
        return cls(
            rings=list(radar.rings),
            sectors=[RadarSectorRead(key=s.key, kind=s.kind, name=s.name) for s in radar.sectors],
            blips=[RadarBlipRead.of(blip) for blip in radar.blips],
            total=radar.total,
            unclassified=radar.unclassified,
            unreadable=[UnreadableRead.of(u) for u in radar.unreadable],
        )


class CapabilityNodeRead(BaseModel):
    element_id: UUID
    name: str
    parent_id: UUID | None
    depth: int
    current: int | None = Field(description="`maturity_current`, 0 to 5.")
    target: int | None = Field(description="`maturity_target`, 0 to 5.")
    gap: int | None = Field(description="target - current; negative when the target is lower.")
    current_level: int | None
    target_level: int | None
    gap_level: int | None
    unreadable: list[str]

    @classmethod
    def of(cls, node: CapabilityNode) -> CapabilityNodeRead:
        return cls(
            element_id=node.element_id,
            name=node.name,
            parent_id=node.parent_id,
            depth=node.depth,
            current=node.current,
            target=node.target,
            gap=node.gap,
            current_level=node.current_level,
            target_level=node.target_level,
            gap_level=node.gap_level,
            unreadable=list(node.unreadable),
        )


class CapabilityMapRead(BaseModel):
    """The capabilities as a tree (depth first), with their maturity and the gap to the target."""

    nodes: list[CapabilityNodeRead] = Field(description=f"At most {MAX_CAPABILITIES}; never cut.")
    total: int
    assessed: int
    targeted: int
    regressions: int = Field(description="Capabilities whose target is below their maturity.")
    unreadable: int
    maturity_max: int = Field(description="The top of the maturity scale; its bottom is 0.")

    @classmethod
    def of(cls, capability_map: CapabilityMap) -> CapabilityMapRead:
        return cls(
            nodes=[CapabilityNodeRead.of(node) for node in capability_map.nodes],
            total=capability_map.total,
            assessed=capability_map.assessed,
            targeted=capability_map.targeted,
            regressions=capability_map.regressions,
            unreadable=capability_map.unreadable,
            maturity_max=capability_map.maturity_max,
        )


class PortfolioApplicationRead(BaseModel):
    element_id: UUID
    name: str
    business_fit: int | None
    technical_fit: int | None
    quadrant: Quadrant | None = Field(description="Computed from the two fits.")
    decision: Quadrant | None = Field(description="The `time_decision` written, if any.")
    diverges: bool = Field(description="A decision is written and it is not the quadrant.")
    unreadable: list[str]

    @classmethod
    def of(cls, application: Application) -> PortfolioApplicationRead:
        return cls(
            element_id=application.element_id,
            name=application.name,
            business_fit=application.business_fit,
            technical_fit=application.technical_fit,
            quadrant=application.quadrant,
            decision=None if application.decision is None else Quadrant(application.decision),
            diverges=application.diverges,
            unreadable=list(application.unreadable),
        )


class PortfolioCellRead(BaseModel):
    business_fit: int
    technical_fit: int
    quadrant: Quadrant
    application_ids: list[UUID]

    @classmethod
    def of(cls, cell: PortfolioCell) -> PortfolioCellRead:
        return cls(
            business_fit=cell.business_fit,
            technical_fit=cell.technical_fit,
            quadrant=cell.quadrant,
            application_ids=list(cell.application_ids),
        )


class PortfolioRead(BaseModel):
    """The application components on the TIME grid, with the decisions taken."""

    threshold: int = Field(description="A fit at or above it is good.")
    applications: list[PortfolioApplicationRead] = Field(
        description=f"At most {MAX_PORTFOLIO_APPLICATIONS}; never cut."
    )
    cells: list[PortfolioCellRead] = Field(description="Every (business, technical) pair.")
    quadrants: dict[Quadrant, int]
    total: int
    unscored: int
    unreadable: int
    diverging: int

    @classmethod
    def of(cls, portfolio: Portfolio) -> PortfolioRead:
        return cls(
            threshold=portfolio.threshold,
            applications=[PortfolioApplicationRead.of(a) for a in portfolio.applications],
            cells=[PortfolioCellRead.of(cell) for cell in portfolio.cells],
            quadrants=dict(portfolio.quadrants),
            total=portfolio.total,
            unscored=portfolio.unscored,
            unreadable=portfolio.unreadable,
            diverging=portfolio.diverging,
        )


# --- Compliance governance (docs/adr/0086, 0087) -------------------------------------------
# The bounds are the domain's, imported. The outcome of a review, whether a dispensation has
# expired and which actions are offered are computed by the server: the SPA draws them and
# decides nothing, exactly as for the engagements.

ReviewTitle = Annotated[str, Field(min_length=1, max_length=MAX_REVIEW_TITLE)]
ReviewSummaryText = Annotated[str, Field(max_length=MAX_REVIEW_SUMMARY)]
AssessmentComment = Annotated[str, Field(max_length=MAX_ASSESSMENT_COMMENT)]
DecisionNote = Annotated[
    str,
    Field(max_length=MAX_DECISION_NOTE, description="Why, in a sentence; kept, never logged."),
]
Justification = Annotated[
    str,
    Field(
        min_length=1,
        max_length=MAX_JUSTIFICATION,
        description="Why the subject cannot meet the criterion yet: required, kept, never logged.",
    ),
]
Conditions = Annotated[
    str,
    Field(max_length=MAX_CONDITIONS, description="What the subject must do meanwhile."),
]
ChangeTitle = Annotated[str, Field(min_length=1, max_length=MAX_CHANGE_TITLE)]
ChangeDescription = Annotated[str, Field(max_length=MAX_CHANGE_DESCRIPTION)]
ChangeAnalysis = Annotated[str, Field(max_length=MAX_CHANGE_ASSESSMENT)]
GovernanceRevision = Annotated[
    int,
    Field(
        ge=1,
        le=2**62,
        description="The `revision` as you read it: a newer one is a 409 `governance_stale`.",
    ),
]
TouchedIds = Annotated[list[UUID], Field(max_length=MAX_CHANGE_ELEMENTS)]


class AssessmentWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    criterion_element_id: UUID = Field(
        description="A principle, a requirement, a constraint or a standard."
    )
    level: ComplianceLevel
    comment: AssessmentComment = ""

    def as_input(self) -> AssessmentInput:
        return AssessmentInput(self.criterion_element_id, self.level, self.comment)


AssessmentLines = Annotated[list[AssessmentWrite], Field(max_length=MAX_REVIEW_CRITERIA)]


class ReviewCreate(BaseModel):
    """A draft review: of an engagement, of an element, or of an element within an engagement."""

    model_config = ConfigDict(extra="forbid")

    title: ReviewTitle
    engagement_id: UUID | None = None
    subject_element_id: UUID | None = None
    summary: ReviewSummaryText = ""
    assessments: AssessmentLines = Field(default_factory=list)


class ReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: GovernanceRevision
    title: ReviewTitle | None = None
    summary: ReviewSummaryText | None = None


class AssessmentsReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: GovernanceRevision
    assessments: AssessmentLines


class ReviewTransitionRequest(BaseModel):
    """`submit` and `reopen` need `ea-editor`; `approve` and `reject` need `ea-approver`."""

    model_config = ConfigDict(extra="forbid")

    action: ReviewAction
    expected_revision: GovernanceRevision
    note: DecisionNote = ""


class DispensationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_element_id: UUID = Field(description="The element let off the criterion.")
    criterion_element_id: UUID = Field(description="The principle, requirement or standard.")
    justification: Justification
    conditions: Conditions = ""
    expires_on: date = Field(
        description=f"The last day it holds: after today, at most {MAX_DISPENSATION_DAYS} days on."
    )
    engagement_id: UUID | None = None
    review_id: UUID | None = None


class DispensationDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: DispensationDecision
    expected_revision: GovernanceRevision
    note: DecisionNote = ""
    expires_on: date | None = Field(
        default=None, description="With `grant` only: a new last day instead of the one asked."
    )


class ChangeRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: ChangeTitle
    description: ChangeDescription = ""
    engagement_id: UUID | None = None
    element_ids: TouchedIds = Field(default_factory=list)


class ChangeAssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classification: ChangeClass
    assessment: ChangeAnalysis = ""
    expected_revision: GovernanceRevision


class ChangeDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "reject"]
    expected_revision: GovernanceRevision
    note: DecisionNote = ""


class ChangeCloseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: GovernanceRevision
    resulting_engagement_id: UUID | None = Field(
        default=None, description="The engagement an approved request led to, if any."
    )


class ChangeClassRead(BaseModel):
    classification: ChangeClass
    consequence: Consequence


class GovernanceTextLimitsRead(BaseModel):
    """The longest each text of the register may be, as the domain refuses it (review M4)."""

    review_title: int
    review_summary: int
    assessment_comment: int
    decision_note: int
    justification: int
    conditions: int
    change_title: int
    change_description: int
    change_assessment: int


class ComplianceCatalogueRead(BaseModel):
    """The vocabulary of governance, as the domain holds it: the SPA keeps no copy."""

    levels: list[ComplianceLevel]
    criterion_types: list[ElementType]
    standard_types: list[ElementType]
    standard_property: str
    change_classes: list[ChangeClassRead]
    max_dispensation_days: int
    text_limits: GovernanceTextLimitsRead

    @classmethod
    def read(cls) -> ComplianceCatalogueRead:
        return cls(
            levels=list(ComplianceLevel),
            criterion_types=sorted(CRITERION_TYPES, key=lambda t: t.value),
            standard_types=sorted(STANDARD_TYPES, key=lambda t: t.value),
            standard_property=STANDARD_PROPERTY,
            change_classes=[
                ChangeClassRead(classification=c, consequence=consequence)
                for c, consequence in CONSEQUENCES.items()
            ],
            max_dispensation_days=MAX_DISPENSATION_DAYS,
            text_limits=GovernanceTextLimitsRead(
                review_title=MAX_REVIEW_TITLE,
                review_summary=MAX_REVIEW_SUMMARY,
                assessment_comment=MAX_ASSESSMENT_COMMENT,
                decision_note=MAX_DECISION_NOTE,
                justification=MAX_JUSTIFICATION,
                conditions=MAX_CONDITIONS,
                change_title=MAX_CHANGE_TITLE,
                change_description=MAX_CHANGE_DESCRIPTION,
                change_assessment=MAX_CHANGE_ASSESSMENT,
            ),
        )


class ReviewOfferRead(BaseModel):
    action: ReviewAction
    needs_approver: bool = Field(description="Whether the gesture is `ea-approver`'s.")


class AssessmentRead(BaseModel):
    criterion_element_id: UUID | None = Field(description="Null once the criterion is deleted.")
    criterion_name: str
    criterion_type: ElementType
    level: ComplianceLevel
    comment: str


class LevelCountRead(BaseModel):
    level: ComplianceLevel
    count: int


class ReviewSummaryRead(BaseModel):
    id: UUID
    title: str
    state: ReviewState
    engagement_id: UUID | None
    subject_element_id: UUID | None
    subject_name: str | None
    engagement_name: str | None = Field(
        default=None,
        description="The engagement's name as copied when the review was opened: kept once it "
        "is deleted.",
    )
    updated_at: datetime
    criteria: int

    @classmethod
    def of(cls, summary: ReviewSummary) -> ReviewSummaryRead:
        return cls(**asdict(summary))


class ReviewPage(BaseModel):
    items: list[ReviewSummaryRead]
    total: int
    limit: int
    offset: int


class ReviewRead(BaseModel):
    id: UUID
    title: str
    summary: str
    state: ReviewState
    engagement_id: UUID | None
    subject_element_id: UUID | None
    subject_name: str | None
    engagement_name: str | None = Field(
        default=None,
        description="The engagement's name as copied when the review was opened: kept once it "
        "is deleted.",
    )
    revision: int
    created_by_sub: str
    submitted_by_sub: str | None
    decided_by_sub: str | None
    decided_at: datetime | None
    decision_note: str
    created_at: datetime
    updated_at: datetime
    assessments: list[AssessmentRead]
    outcome: ReviewOutcome = Field(description="Computed for today: never stored.")
    counts: list[LevelCountRead]
    covered: int = Field(description="Non-conformant lines covered by a dispensation in force.")
    uncovered: int = Field(description="Non-conformant lines no dispensation covers.")
    actions: list[ReviewOfferRead]

    @classmethod
    def of(cls, view: ReviewView) -> ReviewRead:
        review = view.review
        return cls(
            id=review.id,
            title=review.title,
            summary=review.summary,
            state=review.state,
            engagement_id=review.engagement_id,
            subject_element_id=review.subject_element_id,
            subject_name=review.subject_name,
            engagement_name=review.engagement_name,
            revision=review.revision,
            created_by_sub=review.created_by_sub,
            submitted_by_sub=review.submitted_by_sub,
            decided_by_sub=review.decided_by_sub,
            decided_at=review.decided_at,
            decision_note=review.decision_note,
            created_at=review.created_at,
            updated_at=review.updated_at,
            assessments=[
                AssessmentRead(
                    criterion_element_id=a.criterion_element_id,
                    criterion_name=a.criterion_name,
                    criterion_type=a.criterion_type,
                    level=a.level,
                    comment=a.comment,
                )
                for a in view.record.assessments
            ],
            outcome=view.result.outcome,
            counts=[LevelCountRead(level=lvl, count=n) for lvl, n in view.result.counts],
            covered=view.result.covered,
            uncovered=view.result.uncovered,
            actions=[ReviewOfferRead(action=a, needs_approver=b) for a, b in view.actions],
        )


class DispensationRead(BaseModel):
    id: UUID
    subject_element_id: UUID | None = Field(description="Null once the subject is deleted.")
    subject_name: str
    criterion_element_id: UUID | None
    criterion_name: str
    engagement_id: UUID | None
    review_id: UUID | None
    justification: str
    conditions: str
    expires_on: date
    state: DispensationState
    expired: bool = Field(description="Granted and past its last day: computed for today.")
    in_force: bool
    revision: int
    requested_by_sub: str
    decided_by_sub: str | None
    decided_at: datetime | None
    decision_note: str
    created_at: datetime
    decisions: list[DispensationDecision] = Field(
        description="What an approver may decide now; every decision is `ea-approver`'s."
    )

    @classmethod
    def of(cls, view: DispensationView) -> DispensationRead:
        d = view.dispensation
        return cls(
            id=d.id,
            subject_element_id=d.subject_element_id,
            subject_name=d.subject_name,
            criterion_element_id=d.criterion_element_id,
            criterion_name=d.criterion_name,
            engagement_id=d.engagement_id,
            review_id=d.review_id,
            justification=d.justification,
            conditions=d.conditions,
            expires_on=d.expires_on,
            state=d.state,
            expired=view.expired,
            in_force=view.in_force,
            revision=d.revision,
            requested_by_sub=d.requested_by_sub,
            decided_by_sub=d.decided_by_sub,
            decided_at=d.decided_at,
            decision_note=d.decision_note,
            created_at=d.created_at,
            decisions=list(view.decisions),
        )


class DispensationPage(BaseModel):
    items: list[DispensationRead]
    total: int
    limit: int
    offset: int


class ChangeOfferRead(BaseModel):
    action: ChangeRequestAction
    needs_approver: bool = Field(description="Whether the gesture is `ea-approver`'s.")


class TouchedElementRead(BaseModel):
    element_id: UUID
    name: str


class ChangeRequestRead(BaseModel):
    id: UUID
    title: str
    description: str
    state: ChangeRequestState
    engagement_id: UUID | None
    classification: ChangeClass | None
    consequence: Consequence | None = Field(description="What the class advises: never acted on.")
    assessment: str
    revision: int
    requested_by_sub: str
    decided_by_sub: str | None
    decided_at: datetime | None
    decision_note: str
    resulting_engagement_id: UUID | None
    created_at: datetime
    updated_at: datetime
    elements: list[TouchedElementRead]
    actions: list[ChangeOfferRead]

    @classmethod
    def of(cls, view: ChangeRequestView) -> ChangeRequestRead:
        r = view.request
        return cls(
            id=r.id,
            title=r.title,
            description=r.description,
            state=r.state,
            engagement_id=r.engagement_id,
            classification=r.classification,
            consequence=r.consequence,
            assessment=r.assessment,
            revision=r.revision,
            requested_by_sub=r.requested_by_sub,
            decided_by_sub=r.decided_by_sub,
            decided_at=r.decided_at,
            decision_note=r.decision_note,
            resulting_engagement_id=r.resulting_engagement_id,
            created_at=r.created_at,
            updated_at=r.updated_at,
            elements=[TouchedElementRead(element_id=e.element_id, name=e.name) for e in r.elements],
            actions=[ChangeOfferRead(action=a, needs_approver=b) for a, b in view.actions],
        )


class ChangeRequestPage(BaseModel):
    items: list[ChangeRequestRead]
    total: int
    limit: int
    offset: int


class ContractEngagementRead(BaseModel):
    engagement_id: UUID
    name: str


class ContractRead(BaseModel):
    element_id: UUID
    name: str
    approval_state: ApprovalState = Field(description="Its signature is its review (ADR 0048).")
    locked: bool
    valid_from: str | None
    valid_until: str | None
    engagements: list[ContractEngagementRead]

    @classmethod
    def of(cls, contract: ContractView) -> ContractRead:
        return cls(
            element_id=contract.element_id,
            name=contract.name,
            approval_state=ApprovalState(contract.approval),
            locked=contract.locked,
            valid_from=contract.valid_from,
            valid_until=contract.valid_until,
            engagements=[
                ContractEngagementRead(engagement_id=e.engagement_id, name=e.name)
                for e in contract.engagements
            ],
        )


class ContractPage(BaseModel):
    items: list[ContractRead]
    total: int
    limit: int
    offset: int
