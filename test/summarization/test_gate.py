import pytest

from schemas.models import ItemReplacement, SummaryPatch, VerificationReport
from summarization.checklist_qa import issue
from summarization.errors import SummaryError
from summarization.release_gate import apply_patch, decide
from test.summarization.test_pipeline import run

pytestmark = pytest.mark.req("FR10.7")


def test_second_repair_never_allowed_and_nonrepairable_errors_block():
    response, _ = run()
    target = response.summary.decision.items[0].item_id
    qa = VerificationReport(verification_complete=True, verified_batch_ids=["B0000"],
                            issues=[issue("NUMBER_MISMATCH", target)])
    assert decide(response.summary, qa, attempts=0, max_attempts=1).status == "REPAIR_REQUIRED"
    assert decide(response.summary, qa, attempts=1, max_attempts=1).status == "QA_FAILED"
    qa.issues = [issue("SOURCE_INVALID", target)]
    assert decide(response.summary, qa, attempts=0, max_attempts=1).status == "QA_FAILED"


def test_patch_scope_and_original_summary_immutable():
    response, _ = run()
    summary = response.summary
    original = summary.model_dump()
    item = summary.decision.items[0].model_copy(deep=True)
    item.text = item.text + " đã sửa"
    patch = SummaryPatch(replacements=[ItemReplacement(target_id=item.item_id, replacement=item)])
    changed = apply_patch(summary, patch, [item.item_id])
    assert changed != summary
    assert summary.model_dump() == original
    with pytest.raises(SummaryError):
        apply_patch(summary, patch, ["OUT_OF_SCOPE"])


def test_warnings_only_and_incomplete_verification():
    response, _ = run()
    qa = VerificationReport(verification_complete=True, verified_batch_ids=["B0000"], issues=[])
    assert decide(response.summary, qa, attempts=0, max_attempts=1).status == "PASS"
    qa.issues = [issue("STYLE_WARNING", "document", "MINOR")]
    assert decide(response.summary, qa, attempts=0, max_attempts=1).status == "PASS_WITH_WARNINGS"
    qa.verification_complete = False
    assert decide(response.summary, qa, attempts=0, max_attempts=1).status == "QA_FAILED"
