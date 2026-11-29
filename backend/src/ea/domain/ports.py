"""The ports the domain declares and the infrastructure implements.

`repositories/` depends on this module; this module depends on nothing. That is
the arrow `services -> domain <- repositories` from `CLAUDE.md`, made explicit.
"""

from __future__ import annotations

from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID

from ea.domain.analytics import Dimension, RawGroup
from ea.domain.archimate import ElementType, Layer, RelationshipType
from ea.domain.audit import AuditFilter, AuditPage
from ea.domain.auth import Caller
from ea.domain.documents import Document, DocumentSummary
from ea.domain.external import (
    ExternalKind,
    ExternalReference,
    ExternalSnapshot,
    IssueDraft,
)
from ea.domain.files import FileDetails, FileListing, FileMetadata, StoredFile
from ea.domain.model import Element, Relationship
from ea.domain.packages import Package, PackageCounts
from ea.domain.query import ElementQuery, PropertyTest, QueryOrder, RelationTest
from ea.domain.saved_queries import SavedQuery, SavedQuerySummary
from ea.domain.search import DEFAULT_SEARCH_LIMIT, EmbeddedChunk, Passage

if TYPE_CHECKING:
    # Only for annotations: `diagrams` imports `GraphView` from here.
    from ea.domain.adm import (
        Engagement,
        EngagementChange,
        EngagementState,
        EngagementStatus,
        EngagementSummary,
        EngagementWrite,
    )
    from ea.domain.audit import AuditEvent, AuditOf
    from ea.domain.baselines import Baseline, ModelSnapshot, RestorePlan
    from ea.domain.change_requests import (
        ChangeRequest,
        ChangeRequestState,
        ChangeRequestWrite,
    )
    from ea.domain.compliance import (
        ContractView,
        Dispensation,
        DispensationCover,
        DispensationFact,
        DispensationState,
        DispensationWrite,
        ReviewChange,
        ReviewRecord,
        ReviewState,
        ReviewSummary,
        ReviewWrite,
    )
    from ea.domain.diagram_objects import DiagramEdge, DiagramObject, DiagramScene
    from ea.domain.diagram_templates import DiagramTemplate
    from ea.domain.diagrams import Diagram, DiagramNode
    from ea.domain.exchange import ExportedView, ExportScope, PackageNode
    from ea.domain.generated_views import SourceMembers, ViewSource
    from ea.domain.model import StereotypeRef
    from ea.domain.package_versions import Bump, PackageVersion, Publication, PublicationPreview
    from ea.domain.profiles import Profile, Stereotype
    from ea.domain.quality import ViewpointPlacement


@dataclass(slots=True)
class Transaction:
    """The handle of a shared transaction: set `commit` to `False` to roll it back instead."""

    commit: bool = True


@dataclass(frozen=True, slots=True)
class RowRefusal:
    """A row of an import the rules refused: its position in the rows given, and why."""

    index: int
    error: Exception


@dataclass(frozen=True, slots=True)
class GraphView:
    """A connected slice of the repository: the nodes and the edges between them.

    Returned by every traversal, so the caller never has to stitch two lists
    together to draw a diagram.
    """

    elements: tuple[Element, ...]
    relationships: tuple[Relationship, ...]

    @property
    def is_empty(self) -> bool:
        return not self.elements


@dataclass(frozen=True, slots=True)
class Held:
    """How many things a package holds, and the first few of them (`AUDIT_LISTED_IDS`)."""

    count: int = 0
    ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class ElementChange:
    """An element as the repository found it under its lock, and as the patch left it."""

    before: Element
    after: Element


@dataclass(frozen=True, slots=True)
class RelationshipChange:
    """A link as the repository found it under its lock, and as the patch left it."""

    before: Relationship
    after: Relationship


#: A rule the repository applies to an element it holds locked, in the writing
#: transaction; it raises to refuse. A decision taken on a copy read earlier
#: would miss a lock put on the element in between.
ElementGuard = Callable[[Element], None]


@dataclass(frozen=True, slots=True)
class EndsReview:
    """What a link change does to the elements at its two ends (docs/adr/0048).

    `change` is applied to each end read under its row lock — it raises to refuse
    and returns the element as it must be stored — and `audit` says what the
    journal records for an end it really changed. Both are pure and run in the
    transaction that writes the link.
    """

    change: Callable[[Element], Element]
    audit: Callable[[ElementChange], Sequence[AuditEvent]]

    def apply(self, ends: Iterable[Element]) -> list[ElementChange]:
        """Every end, in id order, once each, as it must be stored.

        `ends` are the elements as read under their locks. A link is a change to
        both of its ends: each gets a new revision, and `change` decides what
        else (an approved end goes back to review). `change` raising refuses the
        whole link.
        """
        return [
            ElementChange(before, replace(self.change(before), revision=before.revision + 1))
            for before in sorted({e.id: e for e in ends}.values(), key=lambda e: e.id)
        ]


@dataclass(frozen=True, slots=True)
class ElementRemoval:
    """What a deletion takes: the element, its links, and what the foreign keys cascade.

    Read inside the transaction that deletes, so it is exactly what went.
    """

    element: Element
    #: Exact, while `relationships` holds only the first `AUDIT_LISTED_IDS`: an
    #: event about a hub of ten thousand links must not weigh megabytes.
    relationship_count: int = 0
    relationships: tuple[Relationship, ...] = ()
    documents: Held = Held()
    diagrams: Held = Held()
    #: The ADM engagements that lose a deliverable, a member or their work package with it.
    engagements: Held = Held()


@dataclass(frozen=True, slots=True)
class PackageRemoval:
    """What deleting a package moves, read in the transaction that deletes it."""

    package: Package
    into: UUID | None
    sub_packages: Held = Held()
    elements: Held = Held()
    diagrams: Held = Held()


@dataclass(frozen=True, slots=True)
class ElementFilter:
    """The ways the catalogue can be narrowed. All criteria are combined with AND.

    What a repository compiles. `ElementQuery` is the validated form every
    adapter builds; this narrow struct is what it becomes, and the one place
    the SQL reads it is `architecture_store._matching`.
    """

    element_types: tuple[ElementType, ...] = ()
    layers: tuple[Layer, ...] = ()
    search: str | None = None
    package_id: UUID | None = None
    include_subpackages: bool = True
    root_only: bool = False
    properties: tuple[PropertyTest, ...] = ()
    relations: tuple[RelationTest, ...] = ()
    order: QueryOrder = QueryOrder.NAME
    limit: int = 50
    offset: int = 0
    #: Read the model as it is on this day (docs/adr/0060); `None` filters nothing.
    as_of: date | None = None

    @classmethod
    def from_query(cls, query: ElementQuery) -> ElementFilter:
        return cls(
            element_types=query.element_types,
            layers=query.layers,
            search=query.text,
            package_id=query.package_id,
            include_subpackages=query.include_subpackages,
            root_only=query.root_only,
            properties=query.properties,
            relations=query.relations,
            order=query.order,
            limit=query.limit,
            offset=query.offset,
        )


class ArchitectureRepository(Protocol):
    """Persistence for the architecture graph.

    Every method is async because the only implementation talks to PostgreSQL over
    asyncpg; a synchronous in-memory double satisfying this protocol would still
    have to declare `async def`.
    """

    async def add_element(self, element: Element, *, audit: AuditOf[Element]) -> Element:
        """Store a new element; `audit` is inserted in the same transaction."""
        ...

    async def get_element(self, element_id: UUID) -> Element | None: ...

    async def list_elements(self, criteria: ElementFilter) -> tuple[Element, ...]: ...

    async def count_elements(self, criteria: ElementFilter) -> int: ...

    async def update_element(
        self,
        element_id: UUID,
        change: Callable[[Element], Element],
        *,
        audit: AuditOf[ElementChange],
    ) -> Element:
        """Apply `change` — a pure function — to the element read under its lock.

        Applied in the writer's own transaction, so a concurrent writer's change to
        another field is never undone by a copy read earlier. Only the columns the
        patch really changes are written; a patch that changes nothing writes
        nothing, not even an event (`audit` is not called). `audit` may be a
        function of the `ElementChange`, called in the transaction.
        """
        ...

    async def transition_element(
        self,
        element_id: UUID,
        change: Callable[[Element], Element],
        *,
        audit: AuditOf[ElementChange],
    ) -> Element:
        """Move an element through review, deciding on the row read under its lock.

        `change` receives that row — with its state, its revision and the subject
        that last changed it — and returns the element after the transition, or
        raises to refuse. Only the review columns are written.
        """
        ...

    async def delete_element(
        self,
        element_id: UUID,
        *,
        audit: AuditOf[ElementRemoval],
        guard: ElementGuard | None = None,
        ends: EndsReview | None = None,
    ) -> bool:
        """Remove an element and every relationship attached to it.

        `audit` is written only if a row was deleted; `False` writes nothing.
        `guard` sees the element under its lock, before anything is removed; `ends`
        reviews the elements at the other ends of the links that go with it.
        """
        ...

    async def add_relationship(
        self,
        relationship: Relationship,
        *,
        audit: AuditOf[Relationship],
        ends: EndsReview | None = None,
    ) -> Relationship:
        """Store a link; `ends` reviews its two elements in the same transaction."""
        ...

    async def get_relationship(self, relationship_id: UUID) -> Relationship | None: ...

    async def list_relationships(
        self,
        *,
        element_id: UUID | None = None,
        relationship_types: Sequence[RelationshipType] = (),
        limit: int = 50,
        offset: int = 0,
        as_of: date | None = None,
    ) -> tuple[Relationship, ...]: ...

    async def update_relationship(
        self,
        relationship_id: UUID,
        change: Callable[[Relationship], Relationship],
        *,
        audit: AuditOf[RelationshipChange],
        ends: EndsReview | None = None,
    ) -> Relationship | None:
        """Apply `change` — pure — to the link read under its lock; `None` if it is gone.

        The two elements it joins are locked first (the order every link write uses) and
        put to `ends`. A patch that changes nothing writes nothing: no event, no review.
        """
        ...

    async def delete_relationship(
        self,
        relationship_id: UUID,
        *,
        audit: AuditOf[Relationship],
        ends: EndsReview | None = None,
    ) -> bool: ...

    async def relations_of(
        self,
        element_id: UUID,
        *,
        relationship_types: Sequence[RelationshipType] = (),
    ) -> GraphView:
        """The links attached to one element, with the elements at both ends.

        A `GraphView` rather than a list of relationships because a link is
        unreadable on its own: it stores the ids and the types of its endpoints,
        never their names, which belong to the elements and change without it.
        """
        ...

    async def neighbourhood(
        self,
        element_id: UUID,
        *,
        depth: int = 1,
        relationship_types: Sequence[RelationshipType] = (),
        as_of: date | None = None,
    ) -> GraphView:
        """Everything reachable from an element within `depth` hops, either way."""
        ...

    async def impacted_by(
        self,
        element_id: UUID,
        *,
        depth: int = 5,
        relationship_types: Sequence[RelationshipType] = (),
        as_of: date | None = None,
    ) -> GraphView:
        """What depends on this element — the answer to "what breaks if it fails".

        Follows relationships *against* their direction: if an application
        service serves a business process, the process is impacted by the
        service, not the reverse.
        """
        ...

    async def would_close_a_containment_cycle(self, source_id: UUID, target_id: UUID) -> bool:
        """Whether composing `target` under `source` would make containment cyclic."""
        ...

    async def view_of(
        self, element_ids: Sequence[UUID], *, link_limit: int | None = None
    ) -> GraphView:
        """The elements among these ids that exist, and the links with both ends among them.

        What a saved diagram shows (docs/adr/0031): an id the graph no longer
        holds is simply absent from the answer, never an error. `link_limit` stops the
        read of the links in SQL; a caller that bounds a read asks for one more than it takes.
        """
        ...

    def transaction(self, *, commit: bool) -> AbstractAsyncContextManager[Transaction]:
        """One transaction for several use cases that each call the architecture service."""
        ...


class DocumentRepository(Protocol):
    """Persistence for the markdown attached to elements, and for its index.

    A `DocumentSummary` is what a listing returns and a `Document` what a read
    returns: the difference is the content, and loading a megabyte per row to
    render a list of file names is the mistake the two types prevent.

    The passages are part of this port rather than a second one because they
    are part of the same aggregate: a document's chunks are derived from its
    text and are meaningless beside another version of it. `add` and `replace`
    therefore take both, and write both in one transaction — the two tables are
    in the same database, which is the first time in this codebase that is
    true. See docs/adr/0019.
    """

    async def add(
        self,
        document: Document,
        chunks: Sequence[EmbeddedChunk] = (),
        *,
        audit: AuditOf[Document],
    ) -> Document:
        """Store a new document and its passages, or refuse a name already taken."""
        ...

    async def get(self, document_id: UUID) -> Document | None: ...

    async def list_for_element(self, element_id: UUID) -> tuple[DocumentSummary, ...]:
        """Every document attached to an element, oldest first, without content."""
        ...

    async def replace(
        self,
        document: Document,
        chunks: Sequence[EmbeddedChunk] = (),
        *,
        audit: AuditOf[Document],
    ) -> Document:
        """Overwrite a stored document, and replace its passages with these."""
        ...

    async def delete(self, document_id: UUID, *, audit: AuditOf[Document]) -> bool: ...

    async def all_document_ids(self) -> tuple[UUID, ...]:
        """Every stored document, for the one job that walks the whole corpus.

        Ids and not documents: a reindex reads them back one at a time, so that
        rebuilding the index of a large corpus never holds it all in memory.
        """
        ...

    async def search(
        self,
        embedding: Sequence[float],
        *,
        model: str,
        element_id: UUID | None = None,
        limit: int = DEFAULT_SEARCH_LIMIT,
    ) -> tuple[Passage, ...]:
        """The passages closest to a query vector, nearest first.

        `model` is a filter and not a label: comparing vectors produced by two
        different models yields a number that means nothing, so a passage
        embedded by another one is not a worse match, it is not a match.
        """
        ...


class DiagramRepository(Protocol):
    """Persistence for saved diagrams — see docs/adr/0031."""

    async def list_all(
        self, *, package_ids: Collection[UUID] | None = None, root_only: bool = False
    ) -> tuple[Diagram, ...]:
        """Every diagram, sorted by name, each with its node count.

        `package_ids` keeps only the diagrams filed in one of those packages
        (the service resolves a subtree to ids); `root_only` only the unfiled.
        """
        ...

    async def add(self, diagram: Diagram, *, audit: AuditOf[Diagram]) -> Diagram:
        """Store a new diagram, or refuse a name already taken."""
        ...

    async def get(self, diagram_id: UUID) -> Diagram | None: ...

    async def nodes_of(self, diagram_id: UUID) -> tuple[DiagramNode, ...]: ...

    async def save(self, diagram: Diagram, *, audit: AuditOf[Diagram]) -> Diagram:
        """Overwrite the name, description and update time of a stored diagram."""
        ...

    async def delete(self, diagram_id: UUID, *, audit: AuditOf[Diagram]) -> bool: ...

    async def objects_of(self, diagram_id: UUID) -> tuple[DiagramObject, ...]: ...

    async def edges_of(self, diagram_id: UUID) -> tuple[DiagramEdge, ...]: ...

    async def replace_layout(
        self,
        diagram_id: UUID,
        scene: DiagramScene,
        *,
        revision: int,
        now: datetime,
        audit: AuditOf[DiagramScene],
    ) -> int | None:
        """Replace boxes, notes, groups and routes in one transaction.

        The diagram row is locked first. If its stored revision is not
        `revision` the write is refused with `DiagramRevisionConflictError`;
        otherwise the revision moves on by one and is returned. `None` means
        the diagram is gone. `audit` is given the scene it replaces.
        A live view has no scene of its own: `DiagramLiveError`.
        """
        ...

    async def freeze(
        self,
        diagram_id: UUID,
        nodes: Sequence[DiagramNode],
        *,
        revision: int,
        now: datetime,
        audit: AuditOf[Diagram],
    ) -> int | None:
        """Store the boxes of a live view and make it frozen, in one transaction.

        Under the row's lock: a view that is not live is `DiagramNotLiveError`, a stale
        `revision` a `DiagramRevisionConflictError`. Returns the new revision, or `None`
        if the diagram is gone. `audit` is given the diagram as it was.
        """
        ...

    async def unfreeze(
        self, diagram_id: UUID, *, revision: int, now: datetime, audit: AuditOf[Diagram]
    ) -> int | None:
        """Delete every box, note, group and route and make the view live again.

        Same locking and refusals as `freeze` (a view that is not frozen is `DiagramLiveError`).
        """
        ...

    async def names_using_source(
        self, *, query_id: UUID | None = None, package_id: UUID | None = None
    ) -> tuple[str, ...]:
        """The diagrams that read this query or package."""
        ...


class TemplateRepository(Protocol):
    """Persistence for diagram templates. Every write names its audit, with no default."""

    async def list_all(self) -> tuple[DiagramTemplate, ...]: ...

    async def get(self, template_id: UUID) -> DiagramTemplate | None: ...

    async def add(
        self, template: DiagramTemplate, *, audit: AuditOf[DiagramTemplate]
    ) -> DiagramTemplate:
        """Store a template, or refuse a name already taken."""
        ...

    async def save(
        self, template: DiagramTemplate, *, audit: AuditOf[DiagramTemplate]
    ) -> DiagramTemplate:
        """`audit` is given the template as the transaction read it."""
        ...

    async def delete(self, template_id: UUID, *, audit: AuditOf[DiagramTemplate]) -> bool: ...


class ViewSourceResolver(Protocol):
    """Whatever answers "which elements does this query or package hold"."""

    async def members(self, source: ViewSource, *, limit: int) -> SourceMembers:
        """The first `limit` elements and the total; a missing source is a not-found."""
        ...


class StereotypeSource(Protocol):
    """What the architecture service needs of the profiles: tags to show, rules to check."""

    async def refs_of(self, element_ids: Sequence[UUID]) -> dict[UUID, tuple[StereotypeRef, ...]]:
        """The stereotypes each element carries; an element with none may be absent."""
        ...

    async def stereotypes_of(self, element_id: UUID) -> tuple[Stereotype, ...]:
        """The full stereotypes (with their property rules) one element carries."""
        ...


class ProfileRepository(StereotypeSource, Protocol):
    """Persistence for profiles, their stereotypes and where they are applied.

    Every write names its audit, with no default (`tests/unit/test_audit_coverage.py`):
    the events of a profile write are given the profile as the transaction read it.
    """

    async def list_profiles(self) -> tuple[Profile, ...]: ...

    async def get_profile(self, profile_id: UUID) -> Profile | None: ...

    async def add_profile(self, profile: Profile, *, audit: AuditOf[Profile]) -> Profile:
        """Store a profile and every stereotype it holds in one transaction."""
        ...

    async def save_profile(self, profile: Profile, *, audit: AuditOf[Profile]) -> Profile:
        """Overwrite the name, description and update time only."""
        ...

    async def delete_profile(self, profile_id: UUID, *, audit: AuditOf[Profile]) -> bool:
        """Refused (`StereotypeInUseError`) while one of its stereotypes is applied."""
        ...

    async def list_stereotypes(self) -> tuple[Stereotype, ...]: ...

    async def get_stereotype(self, stereotype_id: UUID) -> Stereotype | None: ...

    async def add_stereotype(
        self, stereotype: Stereotype, *, audit: AuditOf[Profile]
    ) -> Stereotype:
        """`audit` is given the profile as it was before the stereotype joined it."""
        ...

    async def replace_stereotype(
        self, stereotype: Stereotype, *, audit: AuditOf[Profile]
    ) -> Stereotype:
        """Replace a stereotype and, in the same transaction, all its properties.

        Re-typing a stereotype that is applied is refused (`StereotypeInUseError`).
        """
        ...

    async def delete_stereotype(self, stereotype_id: UUID, *, audit: AuditOf[Profile]) -> bool: ...

    async def applied_counts(self, stereotype_ids: Sequence[UUID]) -> dict[UUID, int]:
        """How many elements carry each stereotype; those carried by none are absent."""
        ...

    async def set_for_element(
        self,
        element_id: UUID,
        stereotype_ids: Sequence[UUID],
        *,
        audit: AuditOf[tuple[StereotypeRef, ...]],
        check: Callable[[Mapping[str, Any], Sequence[Stereotype]], None] | None = None,
    ) -> None:
        """Make the set of stereotypes an element carries exactly this one.

        `check` is given the element's properties and the chosen stereotypes' definitions,
        both as read under their locks, and raises to refuse.

        The element is locked and put to `guard_element_write` in the same
        transaction, and touched (a new revision, an author) like any other write to it.
        """
        ...


class AuditRepository(Protocol):
    """Reads the audit trail. Writing is not here: an event is inserted by the
    repository that makes the write it describes, in the same transaction
    (docs/adr/0046)."""

    async def page(self, criteria: AuditFilter) -> AuditPage:
        """Newest first (`at`, then `id`), at most `criteria.limit` events and a cursor."""
        ...


class BaselineRepository(Protocol):
    """Persistence for baselines — docs/adr/0047.

    Every write names its audit, with no default, like the stores of the model
    (`tests/unit/test_audit_coverage.py`). The reads that feed a decision —
    `snapshot_of`, `current_snapshot`, `restore_plan` — each run in one
    transaction at one instant: a link is never read without its element.
    """

    async def list_all(self) -> tuple[Baseline, ...]:
        """Every baseline by name, each with the counts of what it holds."""
        ...

    async def get(self, baseline_id: UUID) -> Baseline | None: ...

    async def create(
        self, baseline: Baseline, *, audit: AuditOf[Baseline], scope: UUID | None = None
    ) -> Baseline:
        """Copy the whole model under this baseline, in one REPEATABLE READ transaction.

        With `scope`, copy only that package and everything below it (`PackageNotFoundError`
        for an absent one).

        Raises `DuplicateBaselineError` for a taken name and
        `BaselineTooLargeError` past the limits; writes nothing then. `audit` is
        given the stored baseline, counts included.
        """
        ...

    async def delete(self, baseline_id: UUID, *, audit: AuditOf[Baseline]) -> bool:
        """Remove the copy only — never a row of the model."""
        ...

    async def snapshot_of(self, baseline_id: UUID) -> ModelSnapshot: ...

    async def current_snapshot(
        self, scope: UUID | None = None, *, known: frozenset[UUID] = frozenset()
    ) -> ModelSnapshot:
        """The live elements, links and boxes of every diagram, as values.

        With `scope`, only that package's subtree *as it is now* and its diagrams, plus the
        elements in `known` wherever they are (`restricted_to`), read at the same instant.
        """
        ...

    async def restore_plan(self, baseline_id: UUID, *, keep_new: bool) -> RestorePlan:
        """What restoring would do now, documents counted. Raises `BaselineNotFoundError`.

        A subtree baseline deletes only what its subtree holds now and writes no box outside
        it, while the plan reads the whole model (so a cascade to a protected element
        anywhere blocks it); `BaselineScopedError` when its package is gone.
        """
        ...

    async def apply_restore(
        self,
        baseline_id: UUID,
        *,
        keep_new: bool,
        expected: RestorePlan,
        now: datetime,
        audit: AuditOf[RestorePlan],
    ) -> None:
        """Re-plan in one SERIALIZABLE transaction and apply it only if it is `expected`.

        A different plan, a protected element touched, a clash or a concurrent
        write raise `RestoreConflictError` / `RestoreBlockedError` and write nothing.
        """
        ...


class Embedder(Protocol):
    """Whatever turns text into a vector — a hosted service, or a fake in a test.

    Two methods rather than one because several embedding families ask for a
    different prefix on a stored passage than on a query, and a model that
    wants none implements both the same way. Getting that backwards costs
    nothing visible and a good deal of recall, so the port makes it a choice
    someone had to make.
    """

    @property
    def model(self) -> str:
        """The name stored beside every vector this produces."""
        ...

    async def embed_passages(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        """Embed passages for storage, in the order they were given."""
        ...

    async def embed_query(self, text: str) -> tuple[float, ...]:
        """Embed one question, to be compared against stored passages."""
        ...


class IpamRepository(Protocol):
    """The three reads the IP address management needs and the catalogue lacks.

    An address is a *property* of an element (docs/adr/0020), so none of these
    is a new store: they are the queries `ElementFilter` cannot express, which
    filters on type, layer and name and never on an attribute.

    They are declared apart from `ArchitectureRepository` because they are a
    different use case, and satisfied by the same PostgreSQL class, which implements
    both — structural typing, so neither protocol has to know about the other.
    """

    async def networks(self) -> tuple[Element, ...]:
        """Every element declaring a prefix, whatever its scope."""
        ...

    async def addressed_elements(self) -> tuple[Element, ...]:
        """Every element carrying an IP address.

        The whole inventory rather than a page: an address is only meaningful
        against the others — which subnet holds it, whether it is free — and a
        page of them would answer none of those questions. It is bounded by how
        many machines are modelled, not by how large the graph is.
        """
        ...

    async def element_at(self, address: str, *, vrf: str) -> Element | None:
        """The one element answering on that address in that scope, if any.

        One and not many: `(vrf, ip_address)` is unique in PostgreSQL — the
        partial unique index `uq_elements_vrf_ip_address` — which is the whole
        reason an element holds a single address rather than a list — see
        `domain/ipam.py`.
        """
        ...


class TimelineRepository(Protocol):
    """The reads behind the plateaus, the gap and the roadmap, and the unit of the gap's write.

    Every read takes a `limit` and applies it in SQL: the service asks for one more than its
    ceiling and refuses the question when it gets it (docs/adr/0061).
    """

    async def plateaus(self, *, limit: int) -> tuple[tuple[Element, int], ...]:
        """Plateaus with the number of elements each composes or aggregates; at most `limit`."""
        ...

    async def members_of(self, plateau_id: UUID, *, limit: int) -> tuple[Element, ...]:
        """The elements a plateau composes or aggregates, by name; at most `limit`."""
        ...

    async def gaps_between(self, a_id: UUID, b_id: UUID, *, limit: int) -> tuple[Element, ...]:
        """The `gap` elements associated to both plateaus, whichever way; at most `limit`."""
        ...

    async def roadmap_elements(
        self,
        element_types: Sequence[ElementType],
        start: date | None,
        end: date | None,
        *,
        limit: int,
    ) -> tuple[Element, ...]:
        """Elements of those types whose validity overlaps `[start, end]` (open ends are
        open), undated ones included; at most `limit`."""
        ...

    async def roadmap_links(
        self, element_ids: Sequence[UUID], *, limit: int
    ) -> tuple[Relationship, ...]:
        """Containment, triggering and realization links with both ends among `element_ids`."""
        ...

    async def lock_gap_pair(self, a_id: UUID, b_id: UUID) -> None:
        """Serialise the writers of a gap between these two plateaus until the transaction ends."""
        ...

    def transaction(self, *, commit: bool) -> AbstractAsyncContextManager[Transaction]:
        """One transaction for several use cases of the architecture service (docs/adr/0052)."""
        ...


class AnalysisRepository(Protocol):
    """The reads the matrix, the quality checks and the dashboards need.

    A fifth port, declared apart from `ArchitectureRepository` for the reason
    `IpamRepository` is: it is a different use case, satisfied by the same
    PostgreSQL class. Nothing here writes — an analysis computes, it does not
    store (docs/adr/0056).
    """

    async def elements_by_ids(
        self, element_ids: Sequence[UUID], *, limit: int | None = None
    ) -> tuple[Element, ...]:
        """The elements among these ids that exist, by name; at most `limit` (a SQL LIMIT).

        Absent ids are missing, not errors.
        """
        ...

    async def links_between(
        self, source_ids: Sequence[UUID], target_ids: Sequence[UUID], *, limit: int | None = None
    ) -> tuple[Relationship, ...]:
        """Every link running from one of `source_ids` to one of `target_ids`; at most `limit`."""
        ...

    async def links_touching(
        self, element_ids: Sequence[UUID], *, limit: int | None = None
    ) -> tuple[Relationship, ...]:
        """Every link with at least one end among these ids; at most `limit` (a SQL LIMIT)."""
        ...

    async def boxes_under_viewpoint(
        self, element_ids: Sequence[UUID], *, limit: int | None = None
    ) -> tuple[ViewpointPlacement, ...]:
        """The boxes of these elements on drawn diagrams (not live views) declaring a viewpoint.

        At most `limit` (a SQL LIMIT) - the quality run reads one past its ceiling
        (docs/adr/0081).
        """
        ...

    async def grouped(
        self,
        dimensions: Sequence[Dimension],
        metric_key: str | None,
        *,
        scope: Sequence[UUID] | None = None,
    ) -> tuple[RawGroup, ...]:
        """Elements grouped by the raw value of each dimension, with partial sums of `metric_key`.

        Raw groups and not buckets: folding spellings together is
        `summarise`'s job, once, so this and the in-memory reference cannot
        disagree. `scope` narrows to those element ids; `None` is the whole
        catalogue.
        """
        ...


class RequirementRepository(Protocol):
    """The one read the requirements coverage needs and the catalogue lacks.

    A requirement is an element and a test or a design realizes it
    (docs/adr/0067), so nothing here is a new store: it is the query
    `ElementFilter` cannot express, because it follows a relationship.
    Declared apart from `ArchitectureRepository`, like the IPAM port, and
    satisfied by the same PostgreSQL class.
    """

    async def traceability(self, *, requirement_limit: int, link_limit: int) -> GraphView:
        """The requirements, the realizations pointing at one, and those links' sources.

        At most `requirement_limit` requirements and `link_limit` links are read — the
        caller asks for one past its ceiling and refuses when it gets it: a coverage
        computed on a page of the requirements would be wrong, silently.
        """
        ...


class AccessTokenVerifier(Protocol):
    """Whatever proves who a bearer token belongs to — Keycloak's JWKS in production."""

    async def verify(self, token: str) -> Caller:
        """The caller the token proves, or `NotAuthenticatedError`."""
        ...


class FileMetadataRepository(Protocol):
    """What PostgreSQL knows about the objects of the bucket — see docs/adr/0039.

    It is a catalogue *of* a store and not the store: the bytes are in MinIO,
    which stays the source of truth for what exists. Every method is keyed by
    `object_key`, because that is the one name both sides share.

    The write side is two methods and not one, because an upload and a
    reconcile know different things. `record` is what an upload learned — it
    read the bytes, so it has a digest and a caller. `note_seen` is what a
    listing learned — a size and a modification time, and nothing about who
    wrote the object or what is in it. Folding them into one call would mean a
    reconcile blanking the uploader of every file the API had stored.

    Neither touches the title, the description or the tags: what a person wrote
    about a file survives that file being replaced. `describe` is the only way
    those change, and it is the only thing an editor can change here.
    """

    async def record(self, metadata: FileMetadata) -> FileMetadata:
        """Store what an upload learned about an object, keeping any description."""
        ...

    async def note_seen(self, stored: StoredFile, *, now: datetime) -> FileMetadata:
        """Store what a listing learned, keeping the description, the uploader and the digest.

        A stored digest is dropped when the object's `etag` says it was replaced
        since: it described bytes that are no longer there, and a digest that is
        quietly wrong is worse than none.
        """
        ...

    async def get(self, key: str) -> FileMetadata | None: ...

    async def for_keys(self, keys: Sequence[str]) -> dict[str, FileMetadata]:
        """What is known about each of these objects, keyed by path.

        A batch and not a call per row: a folder of a thousand files is one
        query, which is the reason this table mirrors the bucket's own facts.
        """
        ...

    async def describe(
        self, key: str, details: FileDetails, *, now: datetime
    ) -> FileMetadata | None:
        """Replace what a person wrote about a file; `None` when no row holds it."""
        ...

    async def forget(self, key: str) -> bool:
        """Drop the row for an object that is no longer in the bucket."""
        ...

    async def all_keys(self) -> tuple[str, ...]:
        """Every object this catalogue holds a row for — the reconcile walks these."""
        ...

    async def with_digest(self, sha256: str) -> tuple[FileMetadata, ...]:
        """Every file whose content is these exact bytes — the same file under two names."""
        ...


class ObjectStore(Protocol):
    """Where files are kept — MinIO in a deployment, a dict in the unit tests.

    `stat` answers `None` for a missing key rather than raising, because
    "is something already there?" is a question, not a failure. `open`
    raises `StoredFileNotFoundError`, because there it is one. See docs/adr/0036.
    """

    async def list_folder(self, prefix: str, *, limit: int) -> FileListing: ...

    async def stat(self, key: str) -> StoredFile | None: ...

    async def put(self, key: str, data: bytes, *, content_type: str) -> StoredFile: ...

    async def open(self, key: str) -> tuple[StoredFile, AsyncIterator[bytes]]: ...

    def walk(self, prefix: str = "") -> AsyncIterator[StoredFile]:
        """Every object under `prefix`, however deep and however many.

        An iterator and not a `FileListing`: this is what a reconcile walks
        (docs/adr/0039), and it is the one read here with no cap on it — a cap
        would silently make the catch-up skip the rest of the bucket. It is
        also why it is not `list_folder(recursive=True)`: a listing is a folder
        a person is looking at, bounded on purpose.
        """
        ...

    async def delete(self, key: str) -> None: ...


class PackageRepository(Protocol):
    """Persistence for the classification tree."""

    async def list_all(self) -> tuple[Package, ...]:
        """Every package, sorted by lower-cased name."""
        ...

    async def counts(self) -> dict[UUID, PackageCounts]:
        """What each package holds directly. A package holding nothing may be absent."""
        ...

    async def get(self, package_id: UUID) -> Package | None: ...

    async def fold_names(self, names: Sequence[str]) -> list[str]:
        """`lower()` of each name as the database computes it, in the same order: the key its
        unique indexes on sibling names compare by, which Python cannot be trusted to compute."""
        ...

    async def add(self, package: Package, *, audit: AuditOf[Package]) -> Package:
        """Store a new package, or refuse a sibling name already taken."""
        ...

    async def save(self, package: Package, *, audit: AuditOf[Package]) -> Package:
        """Overwrite name, description, parent and update time of a stored package.

        `audit` may be a function of the stored package, called in the transaction.
        """
        ...

    async def delete(
        self,
        package_id: UUID,
        *,
        into: UUID | None,
        audit: AuditOf[PackageRemoval],
        require_empty: bool = False,
    ) -> bool:
        """Move the direct sub-packages, elements and diagrams to `into`, then delete.

        `into=None` is the root. One transaction: a sibling name taken at the
        destination refuses everything and moves nothing. `False` if the
        package is gone.

        `require_empty` is the caller saying it asked for no move: nothing is
        moved, and a package that holds anything *at that moment* (counted in
        the same transaction) raises `PackageNotEmptyError`. `into=None` alone
        cannot say it — it means "the root".
        """
        ...

    async def move_elements(
        self,
        element_ids: Sequence[UUID],
        package_id: UUID | None,
        *,
        audit: AuditOf[Mapping[UUID, UUID | None]],
    ) -> None:
        """Put these elements in a package (`None`: the root), all or none.

        Raises `ElementNotFoundError` naming an absent id and
        `PackageNotFoundError` for an absent package; nothing is moved then.
        """
        ...

    async def versions(self, package_id: UUID) -> tuple[PackageVersion, ...]:
        """Every version this package was published under, the latest first."""
        ...

    async def in_force(self) -> dict[UUID, str]:
        """`{package id: version}` for each package that is published right now."""
        ...

    async def preview_publication(self, package_id: UUID, *, bump: Bump) -> PublicationPreview:
        """What publishing would do now. Raises `PackageNotFoundError`,
        `PackageAlreadyFrozenError` (itself or an ancestor is published) or
        `BaselineTooLargeError`; writes nothing."""
        ...

    async def publish(
        self,
        package_id: UUID,
        *,
        publication: Publication,
        by_sub: str,
        by: str,
        now: datetime,
        audit: AuditOf[PackageVersion],
    ) -> PackageVersion:
        """Freeze the subtree: its baseline, its version and its audit event in one transaction."""
        ...

    async def reopen(
        self,
        package_id: UUID,
        *,
        reason: str,
        by_sub: str,
        by: str,
        now: datetime,
        audit: AuditOf[PackageVersion],
    ) -> PackageVersion:
        """Close the version in force. Raises `PackageNotFoundError` or `PackageNotFrozenError`."""
        ...


class EngagementRepository(Protocol):
    """Persistence for the ADM engagements (docs/adr/0083).

    Every write on an existing engagement goes through `change`: the repository locks the
    engagement's row, reads its whole state under that lock, and hands it to `decide` — a
    pure function of the domain that raises to refuse — then writes what it returns. A
    decision taken on a copy read earlier would race another writer.
    """

    async def list_page(
        self, *, status: EngagementStatus | None, limit: int, offset: int
    ) -> tuple[tuple[EngagementSummary, ...], int]:
        """One page of engagements, most recently changed first, and the exact total."""
        ...

    async def get(self, engagement_id: UUID) -> EngagementState | None:
        """The engagement with its runs, deliverables (their elements joined) and members."""
        ...

    async def add(
        self, engagement: Engagement, *, audit: AuditOf[EngagementState]
    ) -> EngagementState:
        """Store a new engagement, or refuse a name already taken."""
        ...

    async def change(
        self,
        engagement_id: UUID,
        decide: Callable[[EngagementState], EngagementChange],
        *,
        audit: AuditOf[EngagementWrite],
    ) -> EngagementState:
        """Decide under the engagement's lock, write the change, and read the state it left."""
        ...

    async def delete(
        self,
        engagement_id: UUID,
        decide: Callable[[EngagementState], None],
        *,
        audit: AuditOf[EngagementState],
    ) -> bool:
        """Delete the engagement once `decide` has accepted it under the lock; `False` if absent."""
        ...


class ComplianceRepository(Protocol):
    """Persistence for the compliance reviews and the dispensation register (docs/adr/0086).

    Every write on an existing review or dispensation locks its row, reads it under that lock,
    and hands it to `decide` — a pure function of the domain that raises to refuse — then writes
    what it returns and the events of the write, in one transaction.
    """

    async def list_reviews(
        self,
        *,
        engagement_id: UUID | None,
        element_id: UUID | None,
        state: ReviewState | None,
        limit: int,
        offset: int,
    ) -> tuple[tuple[ReviewSummary, ...], int]:
        """One page of reviews, most recently changed first, and the exact total."""
        ...

    async def get_review(self, review_id: UUID) -> ReviewRecord | None: ...

    async def add_review(
        self, record: ReviewRecord, *, audit: AuditOf[ReviewRecord]
    ) -> ReviewRecord: ...

    async def change_review(
        self,
        review_id: UUID,
        decide: Callable[[ReviewRecord], ReviewChange],
        *,
        audit: AuditOf[ReviewWrite],
    ) -> ReviewRecord:
        """Decide under the review's lock, write its row and its lines if replaced."""
        ...

    async def delete_review(
        self,
        review_id: UUID,
        decide: Callable[[ReviewRecord], None],
        *,
        audit: AuditOf[ReviewRecord],
    ) -> bool: ...

    async def review_states(self, engagement_id: UUID) -> tuple[ReviewState, ...]:
        """The state of every review of an engagement — what its Compliance Assessment reads."""
        ...

    async def list_dispensations(
        self,
        *,
        state: DispensationState | None,
        element_id: UUID | None,
        expired: bool | None,
        today: date,
        limit: int,
        offset: int,
        cover: DispensationCover | None = None,
    ) -> tuple[tuple[Dispensation, ...], int]:
        """One page of the register, soonest expiry first. `expired` is computed against
        `today`, for a granted one only: "expired" is not a state. `cover` keeps the
        dispensations an engagement's reviews may count (`DispensationCover`, docs/adr/0089)."""
        ...

    async def get_dispensation(self, dispensation_id: UUID) -> Dispensation | None: ...

    async def add_dispensation(
        self, dispensation: Dispensation, *, audit: AuditOf[Dispensation]
    ) -> Dispensation: ...

    async def decide_dispensation(
        self,
        dispensation_id: UUID,
        decide: Callable[[Dispensation], Dispensation],
        *,
        audit: AuditOf[DispensationWrite],
    ) -> Dispensation:
        """Decide under the row's lock. A grant supersedes, in the same transaction, the one in
        force for the same subject and criterion; the partial unique index is the last word."""
        ...

    async def granted_for_subjects(
        self, element_ids: Sequence[UUID], limit: int
    ) -> tuple[DispensationFact, ...]:
        """The granted dispensations whose subject is one of these, at most `limit`."""
        ...

    async def granted_for_review(self, record: ReviewRecord) -> tuple[DispensationFact, ...]:
        """The granted dispensations that may cover a line of this review."""
        ...

    async def contracts(
        self, *, engagement_id: UUID | None, limit: int, offset: int
    ) -> tuple[tuple[ContractView, ...], int]:
        """The `contract` elements, with the engagements whose Architecture Contract they are."""
        ...


class ChangeRequestRepository(Protocol):
    """Persistence for the phase H change requests (docs/adr/0087)."""

    async def list_page(
        self,
        *,
        state: ChangeRequestState | None,
        engagement_id: UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[tuple[ChangeRequest, ...], int]: ...

    async def get(self, request_id: UUID) -> ChangeRequest | None: ...

    async def add(
        self, request: ChangeRequest, *, audit: AuditOf[ChangeRequest]
    ) -> ChangeRequest: ...

    async def change(
        self,
        request_id: UUID,
        decide: Callable[[ChangeRequest], ChangeRequest],
        *,
        audit: AuditOf[ChangeRequestWrite],
    ) -> ChangeRequest:
        """Decide under the request's lock, write it and its events."""
        ...

    async def states(self, engagement_id: UUID) -> tuple[ChangeRequestState, ...]:
        """The state of every request of an engagement — what its Change Request deliverable
        reads."""
        ...


class SavedQueryRepository(Protocol):
    """Persistence for the named, shared filters of the catalogue."""

    async def list_all(self) -> tuple[SavedQuerySummary, ...]:
        """Every saved query, sorted by lower-cased name, without reading a stored query.

        A list that parsed every query would be unreadable the day one of them
        is not: one stale row must not hide the others.
        """
        ...

    async def get(self, query_id: UUID) -> SavedQuery | None:
        """One saved query; raises `InvalidQueryError` when its stored JSON cannot be read."""
        ...

    async def add(self, saved: SavedQuery, *, audit: AuditOf[SavedQuery]) -> SavedQuery:
        """Store a new saved query, or refuse a name already taken."""
        ...

    async def save(self, saved: SavedQuery, *, audit: AuditOf[Mapping[str, Any]]) -> SavedQuery:
        """Overwrite name, description, query and update time; never the author.

        `audit` is a function of the stored row as a plain mapping
        (`saved_query_record_view`), so a row whose JSON can no longer be read
        is still described.
        """
        ...

    async def delete(self, query_id: UUID, *, audit: AuditOf[Mapping[str, Any]]) -> bool: ...


class ExportSnapshot(Protocol):
    """A consistent, read-only reading of the graph, paged in a stable order.

    Pages rather than the whole graph so an export never holds the model in
    memory; one snapshot rather than one read per page so a write landing
    between two pages cannot tear the file (docs/adr/0050).
    """

    async def elements_page(self, offset: int, limit: int) -> tuple[Element, ...]: ...

    async def relationships_page(self, offset: int, limit: int) -> tuple[Relationship, ...]: ...

    async def skipped_views(self) -> int:
        """Views a scoped export leaves out because a box shows an element outside it — counted
        in this very snapshot, so the number and the file agree."""
        ...

    async def check_scope(self) -> None:
        """Run the scope's filter once; a filter the database cannot run is `UnknownScopeError`."""
        ...

    async def packages(self) -> tuple[PackageNode, ...]:
        """The packages of the export, with the parent each names (the scope may cut the tree)."""
        ...

    async def views_page(self, offset: int, limit: int) -> tuple[ExportedView, ...]:
        """Saved diagrams with their boxes, by name; boxes by exported identifier."""
        ...


class ExchangeRepository(Protocol):
    """What the import/export of an exchange file needs beyond the graph's own port."""

    def snapshot(self, scope: ExportScope) -> AbstractAsyncContextManager[ExportSnapshot]:
        """A `REPEATABLE READ`, read-only view of what `scope` selects."""
        ...

    def transaction(self, *, commit: bool) -> AbstractAsyncContextManager[Transaction]:
        """The one transaction every write of an import joins, held by one import at a time.

        Rolled back unless `commit` is still true on a normal exit. A second import
        is refused at once (`ImportInProgressError`), never queued (docs/adr/0052).
        """
        ...

    async def apply_rows[Row](
        self,
        rows: Sequence[Row],
        apply: Callable[[Row], Awaitable[None]],
        *,
        max_refused: int | None = None,
    ) -> list[RowRefusal]:
        """Apply each row in the transaction; a refused row is skipped, the others stay.

        `max_refused` is what this call may still refuse (the default is the whole budget of
        an import, `MAX_REFUSED_ROWS`): an import that calls this twice shares one budget.

        Rows run in batches of one `SAVEPOINT`, and a refusal replays the rows of its batch
        that precede it: `apply` must be re-runnable, deriving its state from what it does now.
        """
        ...

    async def known_elements(self) -> tuple[Element, ...]:
        """Every element of the catalogue — the map an import matches `(type, name)` against."""
        ...

    async def known_relationship_keys(self) -> frozenset[tuple[RelationshipType, UUID, UUID]]:
        """`(type, source, target)` of every link, to tell a new link from an existing one."""
        ...

    async def lock_package_tree(self) -> None:
        """Take the package tree's lock, before any element lock, as a package write does."""
        ...

    async def lock_elements(self, ids: Iterable[UUID]) -> None:
        """Take the row locks of these existing elements, in id order, without writing.

        Done before the first write so that an import and an ordinary write meet the
        elements in the same order (docs/adr/0052, the interlock limit).
        """
        ...


class ExternalSystem(Protocol):
    """A named target: a tool outside the catalogue that can say what an identifier names.

    One implementation per kind of object (`repositories/external_*.py`), built from a
    target the configuration declares — the host is the configuration's, never a caller's.
    `resolve` raises `ExternalRefusedError` when the provider answers that the object is not
    there (or not in the target's allow-list), and `ExternalUnavailableError` for every other
    way it could not be asked. Writing to the provider is `create_issue`, offered only by a
    target declared `writable`; it is never retried (docs/adr/0073).
    """

    @property
    def name(self) -> str: ...

    @property
    def kind(self) -> ExternalKind: ...

    @property
    def web_url(self) -> str:
        """The site the *displayed* address of a reference is built on."""
        ...

    @property
    def writable(self) -> bool: ...

    def allows(self, scope: str) -> bool:
        """Whether the target may read — and open tickets in — this scope (a repository...)."""
        ...

    async def resolve(self, external_id: str) -> ExternalSnapshot: ...

    async def probe(self) -> None:
        """Fail at boot rather than at the first click — see `main._reachable`."""
        ...

    async def create_issue(self, scope: str, draft: IssueDraft) -> str:
        """Open a ticket in `scope` (a repository, a project) and return its identifier.

        `ExternalWriteFailedError` for a refusal, `ExternalWriteTimeoutError` when the
        provider did not answer in time. Not idempotent, and not retried.
        """
        ...


class ExternalReferenceRepository(Protocol):
    """Persistence for the links, and for the title and state cached with them."""

    async def add(
        self, reference: ExternalReference, *, audit: AuditOf[ExternalReference]
    ) -> ExternalReference:
        """Store a link; `DuplicateExternalReferenceError` if the element already cites it."""
        ...

    async def list_for(self, element_id: UUID) -> tuple[ExternalReference, ...]: ...

    async def list_stale(
        self, *, before: datetime, limit: int, targets: Collection[str]
    ) -> tuple[ExternalReference, ...]:
        """References of a resolved kind on one of `targets`, last synced before `before`.

        Ordered by the last *attempt* (else the last sync), oldest first: a line that stays stale
        because its provider is down goes to the back of the queue, it does not hold the front.
        """
        ...

    async def note_attempt(
        self, reference_id: UUID, *, now: datetime, audit: AuditOf[ExternalReference]
    ) -> None:
        """Record that a refresh was tried and did not change the line (a scheduling clock)."""
        ...

    async def get(self, reference_id: UUID) -> ExternalReference | None: ...

    async def delete(self, reference_id: UUID, *, audit: AuditOf[ExternalReference]) -> bool: ...

    async def update_snapshot(
        self,
        reference_id: UUID,
        snapshot: ExternalSnapshot,
        *,
        now: datetime,
        audit: AuditOf[ExternalReference],
        confirmed: bool = True,
    ) -> ExternalReference | None:
        """Replace the cached title and state; `None` when no row holds the id.

        `confirmed=False` (the provider says the object is gone) leaves `synced_at` alone.

        The events are a function of the row replaced: a refresh that changes nothing
        writes no line in the trail.
        """
        ...
