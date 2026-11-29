"""The engagement as a report subject and its governance as report sections (docs/adr/0089).

Pure: the sections read a `Board` and a `ScopedGovernance` already built, and only print them.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from ea.domain.adm import (
    Board,
    Deliverable,
    DeliverableKind,
    Engagement,
    EngagementState,
    EngagementStatus,
    Phase,
    PhaseRun,
    RunState,
    board_of,
)
from ea.domain.approval import ApprovalState
from ea.domain.change_requests import ChangeClass, ChangeRequest
from ea.domain.compliance import (
    ComplianceLevel,
    ComplianceReview,
    ContractView,
    Dispensation,
    DispensationState,
    ReviewOutcome,
    ReviewResult,
)
from ea.domain.quality import QualityReport
from ea.domain.report_html import to_html
from ea.domain.reports import (
    ComplianceSection,
    Heading,
    Paragraph,
    PhasesSection,
    ReportScope,
    ReportTemplate,
    ScopedGovernance,
    ScopedReview,
    Table,
    TextSection,
    build_model,
)

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
TODAY = date(2026, 11, 29)


def an_engagement(**changes: object) -> Engagement:
    engagement = Engagement.create(
        name="Refonte de la facturation",
        scope_package_id=uuid4(),
        created_by_sub="alice",
        now=NOW,
        description="Le périmètre de la facturation.",
    )
    return replace(engagement, **changes)  # type: ignore[arg-type]


def a_board(
    *,
    status: EngagementStatus = EngagementStatus.ACTIVE,
    runs: tuple[PhaseRun, ...] = (),
    deliverables: tuple[Deliverable, ...] = (),
) -> Board:
    state = EngagementState(an_engagement(status=status), runs, deliverables, ())
    return board_of(state)


def a_run(phase: Phase, state: RunState = RunState.IN_PROGRESS) -> PhaseRun:
    return PhaseRun(uuid4(), phase, 1, state, NOW, None, "", "alice")


def a_scope(board: Board | None = None, governance: ScopedGovernance | None = None) -> ReportScope:
    return ReportScope(
        kind="engagement" if board is not None else "package",
        name=board.state.engagement.name if board is not None else "Vente",
        description="",
        diagrams=(),
        elements=(),
        relationships=(),
        engagement=board,
        governance=governance,
    )


def a_template(*sections: PhasesSection | ComplianceSection | TextSection) -> ReportTemplate:
    return ReportTemplate(
        id="essai", version=1, title="Essai", subjects=frozenset({"engagement"}), sections=sections
    )


def tables_of(scope: ReportScope, *sections: PhasesSection | ComplianceSection) -> list[Table]:
    model = build_model(a_template(*sections), scope, (), now=NOW)
    return [block for block in model.blocks if isinstance(block, Table)]


def paragraphs_of(scope: ReportScope, *sections: PhasesSection | ComplianceSection) -> list[str]:
    model = build_model(a_template(*sections), scope, (), now=NOW)
    return [block.text for block in model.blocks if isinstance(block, Paragraph)]


class TestTheEngagementSubject:
    def test_an_engagement_report_prints_its_phases_and_expected_deliverables(self) -> None:
        board = a_board(runs=(a_run(Phase.A),))
        [phases, kinds] = tables_of(
            a_scope(board),
            PhasesSection("Phases", view="phases"),
            PhasesSection("Livrables", view="deliverables"),
        )
        assert phases.headers == ("Phase", "État", "Itération", "Livrables manquants")
        row_a = next(row for row in phases.rows if row[0].startswith("Phase A"))
        assert row_a[1:3] == ("En cours", "1")
        assert "Vision d'architecture" in row_a[3]
        assert len(phases.rows) == len(Phase)
        assert kinds.headers == ("Livrable", "État", "Pièces")
        assert ("Vision d'architecture", "Attendu", "—") in kinds.rows

    def test_the_engagement_s_status_is_said(self) -> None:
        texts = paragraphs_of(
            a_scope(a_board(status=EngagementStatus.CLOSED)), PhasesSection("Phases")
        )
        assert "Statut de l'engagement : Clos." in texts

    def test_a_deliverable_names_its_element_or_its_waiver(self) -> None:
        linked = Deliverable(
            uuid4(),
            DeliverableKind.ARCHITECTURE_VISION,
            uuid4(),
            None,
            NOW,
            "alice",
            element_name="Vision 2027",
            approval=ApprovalState.APPROVED,
        )
        waived = Deliverable(
            uuid4(), DeliverableKind.ARCHITECTURE_ROADMAP, None, "Hors périmètre", NOW, "alice"
        )
        [kinds] = tables_of(
            a_scope(a_board(deliverables=(linked, waived))),
            PhasesSection("Livrables", view="deliverables"),
        )
        assert ("Vision d'architecture", "Accepté", "Vision 2027") in kinds.rows
        assert (
            "Feuille de route d'architecture",
            "Dispensé",
            "Dispensé : Hors périmètre",
        ) in kinds.rows

    def test_on_another_subject_the_phases_say_they_were_not_read(self) -> None:
        texts = paragraphs_of(a_scope(), PhasesSection("Phases"))
        assert texts == ["Non lu : ce chapitre se remplit sur un engagement."]

    def test_the_subject_fields_name_the_engagement(self) -> None:
        board = a_board()
        model = build_model(
            a_template(TextSection("Rapport sur {{subject.name}} ({{subject.kind}})")),
            a_scope(board),
            (),
            now=NOW,
        )
        assert model.title == "Essai — Refonte de la facturation"
        assert "engagement" in to_html(model)


def a_review(
    outcome: ReviewOutcome = ReviewOutcome.NON_CONFORMANT, **changes: object
) -> ScopedReview:
    review = ComplianceReview.create(
        title="Revue du socle", created_by_sub="alice", now=NOW, engagement_id=uuid4()
    )
    result = ReviewResult(
        outcome=outcome,
        counts=tuple((level, 0) for level in ComplianceLevel),
        covered=1,
        uncovered=2,
    )
    return ScopedReview(replace(review, **changes), result)  # type: ignore[arg-type]


def a_dispensation(state: DispensationState, expires_on: date) -> Dispensation:
    dispensation = Dispensation.request(
        subject_element_id=uuid4(),
        subject_name="Facturation",
        criterion_element_id=uuid4(),
        criterion_name="Chiffrer au repos",
        justification="Migration en cours",
        expires_on=date(2027, 1, 31),
        requested_by_sub="alice",
        now=NOW,
        today=TODAY,
    )
    return replace(dispensation, state=state, expires_on=expires_on)


def a_governance(**changes: object) -> ScopedGovernance:
    return replace(ScopedGovernance(today=TODAY), **changes)  # type: ignore[arg-type]


ALL_VIEWS = (
    ComplianceSection("Revues", "reviews"),
    ComplianceSection("Dérogations", "dispensations"),
    ComplianceSection("Contrats", "contracts"),
    ComplianceSection("Demandes", "change_requests"),
    ComplianceSection("Qualité", "quality"),
)


class TestTheGovernanceSections:
    def test_the_compliance_assessment_prints_reviews_dispensations_contracts_and_requests(
        self,
    ) -> None:
        request = replace(
            ChangeRequest.submit(
                title="Ajouter un canal", requested_by_sub="bob", now=NOW, element_ids=[uuid4()]
            ),
            classification=ChangeClass.INCREMENTAL,
        )
        governance = a_governance(
            reviews=(
                a_review(),
                a_review(ReviewOutcome.CONFORMANT, subject_name="Facturation"),
            ),
            dispensations=(
                a_dispensation(DispensationState.GRANTED, date(2027, 1, 31)),
                a_dispensation(DispensationState.GRANTED, date(2026, 11, 1)),
            ),
            contracts=(
                ContractView(uuid4(), "Contrat socle", "approved", False, "2026-01-01", None),
            ),
            change_requests=(request,),
            quality=QualityReport(()).counts,
        )
        reviews, dispensations, contracts, requests, quality = tables_of(
            a_scope(a_board(), governance), *ALL_VIEWS
        )
        assert reviews.rows == (
            ("Revue du socle", "L'engagement", "Brouillon", "Non conforme", "1", "2"),
            ("Revue du socle", "Facturation", "Brouillon", "Conforme", "1", "2"),
        )
        assert [row[2:] for row in dispensations.rows] == [
            ("Accordée", "2027-01-31", "oui"),
            ("Accordée", "2026-11-01", "non"),
        ]
        assert contracts.rows == (("Contrat socle", "Approuvé (signé)", "2026-01-01", "—"),)
        assert requests.rows == (("Ajouter un canal", "Soumise", "Incrémental", "1"),)
        assert ("Orphelin", "Avertissement", "0") in quality.rows
        assert len(quality.rows) == len(QualityReport(()).counts)

    def test_a_compliance_section_with_nothing_says_so(self) -> None:
        texts = paragraphs_of(a_scope(a_board(), a_governance()), *ALL_VIEWS[:4])
        assert texts == [
            "Aucune revue de conformité.",
            "Aucune dérogation.",
            "Aucun contrat d'architecture.",
            "Aucune demande de changement.",
        ]

    def test_an_unclassified_request_prints_a_dash(self) -> None:
        request = ChangeRequest.submit(title="Idée", requested_by_sub="bob", now=NOW)
        [table] = tables_of(
            a_scope(a_board(), a_governance(change_requests=(request,))), ALL_VIEWS[3]
        )
        assert table.rows == (("Idée", "Soumise", "—", "0"),)

    def test_a_partial_quality_run_says_a_zero_proves_nothing(self) -> None:
        texts = paragraphs_of(a_scope(a_board(), a_governance(quality_partial=True)), ALL_VIEWS[4])
        assert texts == [
            "La recherche des doublons a été écourtée : un compte nul n'y prouve rien."
        ]

    @pytest.mark.parametrize("section", ALL_VIEWS)
    def test_without_governance_each_section_says_it_was_not_read(
        self, section: ComplianceSection
    ) -> None:
        model = build_model(a_template(section), a_scope(), (), now=NOW)
        assert model.blocks == (
            Heading(2, section.title),
            Paragraph("Non lu : ce chapitre se remplit sur un engagement."),
        )

    def test_a_template_with_a_compliance_section_needs_governance(self) -> None:
        assert a_template(ALL_VIEWS[0]).needs_governance
        assert not a_template(PhasesSection("Phases")).needs_governance

    def test_a_person_s_text_in_a_title_stays_text(self) -> None:
        governance = a_governance(reviews=(a_review(title="<script>x</script> **gras**"),))
        html = to_html(
            build_model(a_template(ALL_VIEWS[0]), a_scope(a_board(), governance), (), now=NOW)
        )
        assert "<script>x" not in html
        assert "&lt;script&gt;" in html
