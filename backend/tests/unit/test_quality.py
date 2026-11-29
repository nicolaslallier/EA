"""The quality rules, one series per rule: positive, negative, edge."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import ClassVar
from uuid import UUID, uuid4

import pytest

from ea.domain.archimate import ElementType as E
from ea.domain.archimate import RelationshipType as R
from ea.domain.archimate import ViewpointId
from ea.domain.compliance import DispensationFact, DispensationState
from ea.domain.model import Element
from ea.domain.quality import (
    MAX_DUPLICATE_COMPARISONS,
    QualityParams,
    QualityReport,
    RuleCode,
    Severity,
    ViewpointPlacement,
    check_descriptions,
    check_dispensations,
    check_duplicates,
    check_naming,
    check_orphans,
    check_readable_properties,
    check_relationships,
    check_required_properties,
    check_viewpoints,
    page_of,
    run_checks,
    scan_duplicates,
)
from tests.support_analysis import a_link, a_stored_link, an_element

DIAGRAM_ID = UUID("00000000-0000-0000-0000-0000000000d1")


class TestOrphans:
    def test_an_element_with_no_link_is_flagged(self) -> None:
        loner = an_element(E.NODE, "Loner")

        findings = check_orphans([loner], [])

        assert [(f.rule, f.severity, f.element_id) for f in findings] == [
            (RuleCode.ORPHAN, Severity.WARNING, loner.id)
        ]

    def test_a_linked_element_is_not_flagged_at_either_end(self) -> None:
        api = an_element(E.APPLICATION_SERVICE, "Invoice API")
        process = an_element(E.BUSINESS_PROCESS, "Order to cash")

        assert check_orphans([api, process], [a_link(R.SERVING, api, process)]) == []

    @pytest.mark.parametrize("exempt", [E.GROUPING, E.LOCATION, E.PLATEAU])
    def test_containers_are_not_expected_to_be_linked(self, exempt: E) -> None:
        assert check_orphans([an_element(exempt, "Paris")], []) == []

    def test_being_alone_of_its_type_changes_nothing(self) -> None:
        only_one = an_element(E.DATA_OBJECT, "Invoice")

        assert len(check_orphans([only_one], [])) == 1


class TestDescriptions:
    def test_an_empty_description_is_flagged_as_information(self) -> None:
        bare = an_element(E.NODE, "srv-01")

        findings = check_descriptions([bare, an_element(E.NODE, "srv-02", description="Linux")])

        assert [(f.element_id, f.rule, f.severity) for f in findings] == [
            (bare.id, RuleCode.NO_DESCRIPTION, Severity.INFO)
        ]


class TestNaming:
    def test_a_clean_name_passes(self) -> None:
        assert check_naming([an_element(E.APPLICATION_COMPONENT, "Facturation client")]) == []

    def test_a_blank_name_is_flagged(self) -> None:
        blank = replace(an_element(E.NODE, "x"), name="   ")

        assert [f.rule for f in check_naming([blank])] == [RuleCode.NAMING]

    def test_a_double_space_is_flagged(self) -> None:
        assert len(check_naming([an_element(E.NODE, "srv  01")])) == 1

    def test_a_shouting_name_is_flagged_but_a_short_acronym_is_not(self) -> None:
        assert len(check_naming([an_element(E.APPLICATION_COMPONENT, "FACTURATION")])) == 1
        assert check_naming([an_element(E.APPLICATION_COMPONENT, "CRM")]) == []

    def test_a_name_repeating_the_type_is_flagged(self) -> None:
        assert (
            len(check_naming([an_element(E.APPLICATION_COMPONENT, "Application Component")])) == 1
        )

    def test_several_problems_make_one_finding(self) -> None:
        findings = check_naming([an_element(E.NODE, "NODE  ONE")])

        assert len(findings) == 1
        assert findings[0].severity is Severity.INFO


class TestRequiredProperties:
    REQUIRED: ClassVar[dict[E, frozenset[str]]] = {E.APPLICATION_COMPONENT: frozenset({"owner"})}

    def test_a_missing_key_is_flagged_as_a_warning(self) -> None:
        app = an_element(E.APPLICATION_COMPONENT, "Billing")

        findings = check_required_properties([app], self.REQUIRED)

        assert [(f.rule, f.severity) for f in findings] == [
            (RuleCode.MISSING_PROPERTY, Severity.WARNING)
        ]
        assert "owner" in findings[0].message

    def test_an_empty_value_counts_as_missing(self) -> None:
        app = an_element(E.APPLICATION_COMPONENT, "Billing", properties={"owner": "  "})

        assert len(check_required_properties([app], self.REQUIRED)) == 1

    def test_a_filled_key_and_another_type_pass(self) -> None:
        filled = an_element(E.APPLICATION_COMPONENT, "Billing", properties={"owner": "finance"})
        other = an_element(E.NODE, "srv-01")

        assert check_required_properties([filled, other], self.REQUIRED) == []

    def test_required_statement_and_rationale_report_a_bare_principle(self) -> None:
        # The setting docs/adr/0082 recommends for the TOGAF principles: no rule of its own.
        params = QualityParams.from_settings(0.9, {"principle": ["statement", "rationale"]})
        bare = an_element(E.PRINCIPLE, "Réutiliser avant d'acheter")
        stated = an_element(
            E.PRINCIPLE, "Données partagées", properties={"statement": "s", "rationale": "r"}
        )

        findings = check_required_properties([bare, stated], params.required_properties)

        assert [(f.rule, f.element_id) for f in findings] == [
            (RuleCode.MISSING_PROPERTY, bare.id),
            (RuleCode.MISSING_PROPERTY, bare.id),
        ]
        assert "rationale" in findings[0].message
        assert "statement" in findings[1].message


class TestTheParameters:
    def test_they_are_read_from_settings_shaped_values(self) -> None:
        params = QualityParams.from_settings(0.8, {"application_component": ["owner", "tier"]})

        assert params.similarity == 0.8
        assert params.required_properties == {E.APPLICATION_COMPONENT: frozenset({"owner", "tier"})}

    def test_an_unknown_element_type_is_refused_by_name(self) -> None:
        with pytest.raises(ValueError, match="bogus"):
            QualityParams.from_settings(0.9, {"bogus": ["owner"]})

    def test_a_property_key_that_is_not_an_identifier_is_refused(self) -> None:
        with pytest.raises(ValueError, match="1bad"):
            QualityParams.from_settings(0.9, {"node": ["1bad"]})

    def test_a_similarity_outside_zero_to_one_is_refused(self) -> None:
        with pytest.raises(ValueError, match="similarity"):
            QualityParams.from_settings(1.5, {})


class TestDuplicates:
    def pair(self, one: str, other: str, *, type_: E = E.APPLICATION_COMPONENT):  # type: ignore[no-untyped-def]
        return an_element(type_, one), an_element(type_, other)

    def flagged(self, a, b, similarity: float = 0.9):  # type: ignore[no-untyped-def]
        findings = check_duplicates([a, b], similarity)
        assert len(findings) == 1
        assert {findings[0].element_id, findings[0].related_id} == {a.id, b.id}
        assert findings[0].rule is RuleCode.DUPLICATE_PROBABLE
        assert findings[0].severity is Severity.WARNING

    def test_names_equal_after_case_are_flagged(self) -> None:
        self.flagged(*self.pair("Facturation", "facturation"))

    def test_names_equal_after_accents_are_flagged(self) -> None:
        self.flagged(*self.pair("Café", "Cafe"))

    def test_names_equal_after_punctuation_are_flagged(self) -> None:
        self.flagged(*self.pair("Billing API", "Billing-API"))

    def test_very_similar_names_are_flagged_over_the_threshold(self) -> None:
        self.flagged(*self.pair("Facturation client", "Facturation clients"))

    def test_the_threshold_is_a_parameter(self) -> None:
        a, b = self.pair("Facturation client", "Facturation clients")

        assert check_duplicates([a, b], 0.999) == []

    def test_different_names_are_not_flagged(self) -> None:
        a, b = self.pair("Billing", "Backup")

        assert check_duplicates([a, b], 0.9) == []

    def test_the_same_name_under_two_types_is_not_a_duplicate(self) -> None:
        a = an_element(E.APPLICATION_COMPONENT, "Billing")
        b = an_element(E.BUSINESS_PROCESS, "Billing")

        assert check_duplicates([a, b], 0.9) == []

    def test_an_element_alone_of_its_type_has_no_duplicate(self) -> None:
        assert check_duplicates([an_element(E.NODE, "srv-01")], 0.9) == []

    def test_three_copies_make_two_findings_and_never_flag_the_first(self) -> None:
        copies = [an_element(E.NODE, name) for name in ("srv-01", "SRV-01", "srv 01")]

        findings = check_duplicates(copies, 0.9)

        assert len(findings) == 2
        first = min(copies, key=lambda e: (e.name, str(e.id)))
        assert first.id not in {f.element_id for f in findings}


class TestInconsistentRelationships:
    def test_a_legal_link_is_not_flagged(self) -> None:
        api = an_element(E.APPLICATION_SERVICE, "Invoice API")
        process = an_element(E.BUSINESS_PROCESS, "Order to cash")

        assert check_relationships([api, process], [a_link(R.SERVING, api, process)]) == []

    def test_a_link_the_metamodel_would_refuse_today_is_an_error(self) -> None:
        data = an_element(E.DATA_OBJECT, "Invoice")
        process = an_element(E.BUSINESS_PROCESS, "Order to cash")

        findings = check_relationships([data, process], [a_stored_link(R.SERVING, data, process)])

        assert [(f.rule, f.severity, f.element_id, f.related_id) for f in findings] == [
            (RuleCode.INCONSISTENT_RELATIONSHIP, Severity.ERROR, data.id, process.id)
        ]

    def test_a_containment_cycle_is_one_error(self) -> None:
        a = an_element(E.APPLICATION_COMPONENT, "A")
        b = an_element(E.APPLICATION_COMPONENT, "B")

        findings = check_relationships(
            [a, b], [a_link(R.COMPOSITION, a, b), a_link(R.COMPOSITION, b, a)]
        )

        assert len(findings) == 1
        assert "boucle" in findings[0].message

    def test_a_self_composition_is_reported_once_not_twice(self) -> None:
        a = an_element(E.APPLICATION_COMPONENT, "A")

        findings = check_relationships([a], [a_stored_link(R.COMPOSITION, a, a)])

        assert len(findings) == 1

    def test_a_chain_is_not_a_cycle(self) -> None:
        a, b, c = (an_element(E.APPLICATION_COMPONENT, name) for name in "ABC")

        links = [a_link(R.COMPOSITION, a, b), a_link(R.COMPOSITION, b, c)]

        assert check_relationships([a, b, c], links) == []

    def test_an_end_outside_the_scope_is_named_by_its_type(self) -> None:
        data = an_element(E.DATA_OBJECT, "Invoice")
        outside = an_element(E.BUSINESS_PROCESS, "Order to cash")

        findings = check_relationships([data], [a_stored_link(R.SERVING, data, outside)])

        assert findings[0].related_name == "business_process"


class TestRunningThemAll:
    def model(self):  # type: ignore[no-untyped-def]
        app = an_element(E.APPLICATION_COMPONENT, "Billing")
        data = an_element(E.DATA_OBJECT, "Invoice", description="Facture")
        process = an_element(E.BUSINESS_PROCESS, "Order to cash", description="Flux")
        loner = an_element(E.NODE, "Loner", description="seul")
        links = [a_stored_link(R.SERVING, data, process)]
        return [app, data, process, loner], links, (app, data, process, loner)

    def test_errors_come_before_warnings_before_information(self) -> None:
        elements, links, _ = self.model()

        report = run_checks(elements, links, QualityParams())

        order = [f.severity for f in report.findings]
        assert order == sorted(order, key=["error", "warning", "info"].index)
        assert order[0] is Severity.ERROR

    def test_within_a_severity_findings_are_sorted_by_element_name(self) -> None:
        elements, links, _ = self.model()

        report = run_checks(elements, links, QualityParams())

        warnings = [f.element_name for f in report.findings if f.severity is Severity.WARNING]
        assert warnings == sorted(warnings, key=str.casefold)

    def test_the_counts_list_every_rule_zeros_included(self) -> None:
        elements, links, _ = self.model()

        report = run_checks(elements, links, QualityParams())

        counts = {c.rule: c.count for c in report.counts}
        assert set(counts) == set(RuleCode)
        assert counts[RuleCode.INCONSISTENT_RELATIONSHIP] == 1
        assert counts[RuleCode.DUPLICATE_PROBABLE] == 0

    def test_it_is_deterministic(self) -> None:
        elements, links, _ = self.model()

        assert run_checks(elements, links, QualityParams()) == run_checks(
            list(reversed(elements)), links, QualityParams()
        )

    def test_an_empty_model_has_no_finding(self) -> None:
        assert run_checks([], [], QualityParams()) == QualityReport(findings=())

    def test_required_properties_and_threshold_come_from_the_parameters(self) -> None:
        a = an_element(E.APPLICATION_COMPONENT, "Facturation client", description="d")
        b = an_element(E.APPLICATION_COMPONENT, "Facturation clients", description="d")
        link = a_link(R.FLOW, a, b)
        strict = QualityParams(
            similarity=0.99, required_properties={E.APPLICATION_COMPONENT: frozenset({"owner"})}
        )

        report = run_checks([a, b], [link], strict)

        rules = {f.rule for f in report.findings}
        assert RuleCode.MISSING_PROPERTY in rules
        assert RuleCode.DUPLICATE_PROBABLE not in rules


class TestPaging:
    def report(self) -> QualityReport:
        elements = [an_element(E.NODE, f"n{index}") for index in range(5)]
        return run_checks(elements, [], QualityParams())  # 5 orphans + 5 missing descriptions

    def test_a_page_has_a_cursor_to_the_next_one(self) -> None:
        report = self.report()

        first = page_of(report, limit=4)
        second = page_of(report, limit=4, cursor=first.next_cursor or 0)
        last = page_of(report, limit=4, cursor=second.next_cursor or 0)

        assert (len(first.findings), len(second.findings), len(last.findings)) == (4, 4, 2)
        assert first.next_cursor == 4 and last.next_cursor is None

    def test_filters_narrow_the_findings_but_not_the_counts(self) -> None:
        report = self.report()

        page = page_of(report, severity=Severity.INFO)

        assert {f.rule for f in page.findings} == {RuleCode.NO_DESCRIPTION}
        assert page.report.counts == report.counts

    def test_a_code_filter(self) -> None:
        page = page_of(self.report(), code=RuleCode.ORPHAN)

        assert {f.rule for f in page.findings} == {RuleCode.ORPHAN}

    def test_a_cursor_past_the_end_is_an_empty_last_page(self) -> None:
        page = page_of(self.report(), cursor=999)

        assert (page.findings, page.next_cursor) == ((), None)


class TestReadableProperties:
    def test_a_cost_that_is_not_a_number_is_flagged_as_information(self) -> None:
        pricey = an_element(E.NODE, "srv", properties={"cost": "1 200 €"})

        findings = check_readable_properties([pricey])

        assert [(f.rule, f.severity, f.element_id) for f in findings] == [
            (RuleCode.UNREADABLE_PROPERTY, Severity.INFO, pricey.id)
        ]
        assert "cost" in findings[0].message and "1 200 €" in findings[0].message

    def test_a_tolerated_spelling_is_not_flagged(self) -> None:
        ok = an_element(E.NODE, "srv", properties={"cost": "1 200,50"})

        assert check_readable_properties([ok]) == []

    def test_a_risk_outside_the_enumeration_is_flagged(self) -> None:
        odd = an_element(E.NODE, "srv", properties={"risk": "inconnu"})

        assert len(check_readable_properties([odd])) == 1

    def test_an_unreadable_standard_status_is_reported(self) -> None:
        odd = an_element(E.SYSTEM_SOFTWARE, "PostgreSQL", properties={"standard_status": "adopt"})

        findings = check_readable_properties([odd])

        assert [f.rule for f in findings] == [RuleCode.UNREADABLE_PROPERTY]
        assert "standard_status" in findings[0].message

    def test_an_unreadable_maturity_is_reported(self) -> None:
        odd = an_element(E.CAPABILITY, "Facturer", properties={"maturity_current": "3,5"})

        findings = check_readable_properties([odd])

        assert [f.rule for f in findings] == [RuleCode.UNREADABLE_PROPERTY]
        assert "maturity_current" in findings[0].message

    def test_an_absent_or_blank_value_is_not_unreadable(self) -> None:
        elements = [an_element(E.NODE, "a"), an_element(E.NODE, "b", properties={"cost": "  "})]

        assert check_readable_properties(elements) == []

    def test_a_key_the_catalogue_does_not_read_is_left_alone(self) -> None:
        assert (
            check_readable_properties([an_element(E.NODE, "a", properties={"owner": "???"})]) == []
        )

    def test_the_run_includes_it(self) -> None:
        pricey = an_element(E.NODE, "srv", properties={"cost": "n/a"}, description="d")

        report = run_checks([pricey], [], QualityParams())

        assert RuleCode.UNREADABLE_PROPERTY in {f.rule for f in report.findings}


class TestTheDuplicateScanIsBounded:
    """Pairwise similarity is quadratic: past a budget of comparisons the rule stops and says so."""

    def anagrams(self, count: int, length: int = 200):  # type: ignore[no-untyped-def]
        import random

        rng = random.Random(7)
        base = list("a" + "bcdefghij" * (length // 9))
        names = []
        for _ in range(count):
            rest = base[1:]
            rng.shuffle(rest)
            names.append("a" + "".join(rest))
        return [an_element(E.NODE, name) for name in names]

    def test_an_adversarial_block_stops_at_the_budget_and_is_flagged_partial(self) -> None:
        scan = scan_duplicates(self.anagrams(400), 0.9)

        assert scan.partial is True
        assert scan.comparisons <= MAX_DUPLICATE_COMPARISONS

    def test_a_small_model_is_scanned_completely(self) -> None:
        scan = scan_duplicates([an_element(E.NODE, "Billing"), an_element(E.NODE, "Backup")], 0.9)

        assert (scan.partial, scan.comparisons) == (False, 1)

    def test_only_a_prefix_of_a_long_name_is_compared(self) -> None:
        one = an_element(E.NODE, "a" * 500 + "x")
        other = an_element(E.NODE, "a" * 500 + "y")

        assert len(scan_duplicates([one, other], 0.9).findings) == 1

    def test_the_report_says_when_the_duplicate_rule_was_cut(self) -> None:
        report = run_checks(self.anagrams(400), [], QualityParams())

        assert report.partial is True


class TestViewpoints:
    """A box a diagram's viewpoint does not admit (docs/adr/0081)."""

    def _placed(self, element: Element, viewpoint: ViewpointId) -> ViewpointPlacement:
        return ViewpointPlacement(
            element_id=element.id,
            diagram_id=DIAGRAM_ID,
            diagram_name="Organisation",
            viewpoint=viewpoint,
        )

    def test_a_box_outside_its_diagrams_viewpoint_is_a_warning(self) -> None:
        node = an_element(E.NODE, "srv-01")

        findings = check_viewpoints([node], [self._placed(node, ViewpointId.ORGANIZATION)])

        assert [(f.rule, f.severity, f.element_id) for f in findings] == [
            (RuleCode.OUTSIDE_VIEWPOINT, Severity.WARNING, node.id)
        ]
        assert "Organization" in findings[0].message

    def test_a_conforming_box_yields_no_finding(self) -> None:
        actor = an_element(E.BUSINESS_ACTOR, "Client")

        assert check_viewpoints([actor], [self._placed(actor, ViewpointId.ORGANIZATION)]) == []

    def test_the_finding_names_the_diagram_as_related(self) -> None:
        node = an_element(E.NODE, "srv-01")

        (finding,) = check_viewpoints([node], [self._placed(node, ViewpointId.ORGANIZATION)])

        assert (finding.related_id, finding.related_name) == (DIAGRAM_ID, "Organisation")

    def test_a_placement_of_an_element_outside_the_scope_is_ignored(self) -> None:
        node = an_element(E.NODE, "srv-01")

        assert check_viewpoints([], [self._placed(node, ViewpointId.ORGANIZATION)]) == []

    def test_the_run_reports_it_and_counts_the_new_rule_at_zero(self) -> None:
        node = an_element(E.NODE, "srv-01")

        clean = run_checks([node], [], QualityParams())
        found = run_checks(
            [node], [], QualityParams(), placements=[self._placed(node, ViewpointId.ORGANIZATION)]
        )

        assert {c.rule: c.count for c in clean.counts}[RuleCode.OUTSIDE_VIEWPOINT] == 0
        assert {c.rule: c.count for c in found.counts}[RuleCode.OUTSIDE_VIEWPOINT] == 1


class TestExpiredDispensations:
    """The rule `dispensation_expired` (docs/adr/0086, E12)."""

    TODAY: ClassVar = date(2026, 9, 7)

    def fact(self, subject: Element, **overrides: object) -> DispensationFact:
        fields: dict[str, object] = {
            "id": uuid4(),
            "subject_element_id": subject.id,
            "criterion_element_id": uuid4(),
            "criterion_name": "Données maîtres uniques",
            "state": DispensationState.GRANTED,
            "expires_on": self.TODAY - timedelta(days=1),
        }
        return DispensationFact(**{**fields, **overrides})  # type: ignore[arg-type]

    def test_an_expired_dispensation_is_reported_on_its_subject(self) -> None:
        crm = an_element(E.APPLICATION_COMPONENT, "CRM")

        [finding] = check_dispensations([crm], [self.fact(crm)], self.TODAY)

        assert (finding.rule, finding.severity) == (
            RuleCode.DISPENSATION_EXPIRED,
            Severity.WARNING,
        )
        assert finding.element_id == crm.id
        assert "2026-09-06" in finding.message

    def test_the_criterion_is_named_as_the_related_element(self) -> None:
        crm = an_element(E.APPLICATION_COMPONENT, "CRM")
        fact = self.fact(crm)

        [finding] = check_dispensations([crm], [fact], self.TODAY)

        assert (finding.related_id, finding.related_name) == (
            fact.criterion_element_id,
            "Données maîtres uniques",
        )

    def test_a_dispensation_in_force_is_not_reported(self) -> None:
        crm = an_element(E.APPLICATION_COMPONENT, "CRM")
        last_day = self.fact(crm, expires_on=self.TODAY)
        assert check_dispensations([crm], [last_day], self.TODAY) == []

    @pytest.mark.parametrize(
        "state",
        [
            DispensationState.REVOKED,
            DispensationState.SUPERSEDED,
            DispensationState.REQUESTED,
            DispensationState.REFUSED,
        ],
    )
    def test_a_revoked_superseded_or_requested_one_is_not_reported(
        self, state: DispensationState
    ) -> None:
        crm = an_element(E.APPLICATION_COMPONENT, "CRM")
        assert check_dispensations([crm], [self.fact(crm, state=state)], self.TODAY) == []

    def test_a_subject_outside_the_scope_or_deleted_is_not_reported(self) -> None:
        crm = an_element(E.APPLICATION_COMPONENT, "CRM")
        elsewhere = an_element(E.NODE, "Ailleurs")
        gone = self.fact(crm, subject_element_id=None)
        assert check_dispensations([elsewhere], [self.fact(crm), gone], self.TODAY) == []

    def test_the_counts_list_the_new_rule_at_zero(self) -> None:
        report = run_checks([], [], QualityParams())
        counts = {c.rule: c.count for c in report.counts}
        assert counts[RuleCode.DISPENSATION_EXPIRED] == 0

    def test_a_run_without_facts_is_the_run_of_before(self) -> None:
        crm = an_element(E.APPLICATION_COMPONENT, "CRM")
        before = run_checks([crm], [], QualityParams())
        # Facts without a day are not read: the eight rules of before, and nothing more.
        assert run_checks([crm], [], QualityParams(), (), [self.fact(crm)]) == before
        with_day = run_checks([crm], [], QualityParams(), (), [self.fact(crm)], self.TODAY)
        assert len(with_day.findings) == len(before.findings) + 1
