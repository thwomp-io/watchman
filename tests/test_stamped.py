"""Clock-stamped corpus files: capture blocks and session reports."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from harness import clock, stamped

PT = ZoneInfo("America/Los_Angeles")
AFTERNOON = datetime(2026, 12, 4, 16, 12, tzinfo=PT)  # a Friday
MORNING = AFTERNOON.replace(hour=9)


@pytest.fixture(autouse=True)
def _pacific(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    monkeypatch.setattr(stamped, "overlay_get", lambda *a, default=None, **k: default)


def test_the_first_block_creates_the_file_and_later_ones_continue_the_numbers(tmp_path: Path) -> None:
    one = stamped.append_capture("career", "the kickoff call", "They said it went fine.",
                                 tracker_path=tmp_path, when="the afternoon", now=AFTERNOON)
    assert (one.path, one.created, one.number) == ("narratives/captures/career-2026-12-04.md", True, 1)
    assert one.header == "## Block 1 — the kickoff call (Fri 12/4, the afternoon; block written 16:12 PT)"
    two = stamped.append_capture("career", "the dates", tracker_path=tmp_path,
                                 now=AFTERNOON.replace(minute=23))
    assert (two.created, two.number) == (False, 2)
    assert two.header == "## Block 2 — the dates (Fri 12/4; block written 16:23 PT)"
    text = (tmp_path / one.path).read_text()
    front = "---\ndate: 2026-12-04\ntags:\n  - career\n  - capture\n---\n\n"
    assert text.startswith(front + "# Career capture — 2026-12-04\n")
    assert "They said it went fine.\n\n## Block 2 — the dates" in text


def test_a_lane_with_its_own_captures_folder_uses_it(tmp_path: Path) -> None:
    (tmp_path / "narratives" / "career" / "captures").mkdir(parents=True)
    done = stamped.append_capture("career", "x", tracker_path=tmp_path, name="career-meta", now=AFTERNOON)
    assert done.path == "narratives/career/captures/career-meta-2026-12-04.md"


def test_a_block_after_midnight_continues_yesterdays_file_and_says_so(tmp_path: Path) -> None:
    stamped.append_capture("finance", "the evening", tracker_path=tmp_path, now=AFTERNOON)
    late = datetime(2026, 12, 5, 0, 40, tzinfo=PT)
    done = stamped.append_capture("finance", "the verdict", tracker_path=tmp_path, now=late)
    assert done.path.endswith("finance-2026-12-04.md") and done.number == 2
    assert done.header == "## Block 2 — the verdict (Sat 12/5, after midnight; block written 00:40 PT)"
    # asked to start fresh, or once the morning has come, it is today's file
    fresh = stamped.append_capture("finance", "new day", tracker_path=tmp_path, now=late, new_file=True)
    assert fresh.path.endswith("finance-2026-12-05.md") and fresh.number == 1
    morning = stamped.append_capture("career", "x", tracker_path=tmp_path,
                                     now=datetime(2026, 12, 5, 4, 0, tzinfo=PT))
    assert morning.path.endswith("career-2026-12-05.md")


def test_block_numbers_follow_the_highest_in_the_file(tmp_path: Path) -> None:
    folder = tmp_path / "narratives" / "captures"
    folder.mkdir(parents=True)
    (folder / "travel-2026-12-04.md").write_text("# x\n\n## Block 1 — a\n\n## Block 7 — b (hand-numbered)\n")
    assert stamped.append_capture("travel", "c", tracker_path=tmp_path, now=AFTERNOON).number == 8


def test_a_report_is_named_by_the_clock_and_never_overwritten(tmp_path: Path) -> None:
    done = stamped.new_report("pm", "Kickoff notes; the next steps!", "Body.", tracker_path=tmp_path,
                              model="some-model", tags=["finance"], now=AFTERNOON)
    assert done.path == "reports/sessions/2026-12-04-pm-kickoff-notes-the-next-steps.md"
    text = (tmp_path / done.path).read_text()
    fields = 'date: 2026-12-04\ntime: "16:12 PT"\nlane: pm\nmodel: some-model\n'
    assert fields + "tags:\n  - pm\n  - session-report\n  - finance\n" in text
    assert "# pm 2026-12-04: Kickoff notes; the next steps!\n\nBody.\n" in text
    with pytest.raises(stamped.StampError, match="already exists"):
        stamped.new_report("pm", "Kickoff notes; the next steps!", tracker_path=tmp_path, now=AFTERNOON)


def test_an_addendum_goes_on_the_lanes_newest_report_with_the_next_number(tmp_path: Path) -> None:
    with pytest.raises(stamped.StampError, match="does not exist"):
        stamped.append_report("qa", "x", tracker_path=tmp_path, now=AFTERNOON)
    stamped.new_report("qa", "older", tracker_path=tmp_path, now=AFTERNOON.replace(day=2))
    newest = stamped.new_report("qa", "newer", tracker_path=tmp_path, now=AFTERNOON.replace(day=3))
    stamped.new_report("pm", "not mine", tracker_path=tmp_path, now=AFTERNOON)
    one = stamped.append_report("qa", "the leftovers", "Did them.", tracker_path=tmp_path, now=AFTERNOON)
    two = stamped.append_report("qa", "the wrap", tracker_path=tmp_path, now=AFTERNOON.replace(hour=18))
    assert one.path == two.path == newest.path
    assert one.header == "## Addendum 1, Fri 12/4 16:12 PT: the leftovers"
    assert two.header == "## Addendum 2, Fri 12/4 18:12 PT: the wrap"
    with pytest.raises(stamped.StampError, match="no travel report"):
        stamped.append_report("travel", "x", tracker_path=tmp_path, now=AFTERNOON)


def test_writes_stay_inside_the_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    corpus = tmp_path / "corpus"
    (corpus / "narratives").mkdir(parents=True)
    os.symlink(outside, corpus / "narratives" / "captures")
    with pytest.raises(stamped.StampError, match="symlink"):
        stamped.append_capture("career", "x", tracker_path=corpus, now=AFTERNOON)
    assert list(outside.iterdir()) == []
    # a configured directory may not climb out either
    monkeypatch.setattr(stamped, "reports_dir", lambda: Path("../elsewhere"))
    with pytest.raises(stamped.StampError, match="inside the corpus"):
        stamped.new_report("pm", "x", tracker_path=corpus, now=AFTERNOON)
    # nor may a planted link stand in for the day's file
    real = tmp_path / "plain"
    (real / "narratives" / "captures").mkdir(parents=True)
    victim = tmp_path / "victim.md"
    victim.write_text("mine\n")
    os.symlink(victim, real / "narratives" / "captures" / "career-2026-12-04.md")
    with pytest.raises(stamped.StampError):
        stamped.append_capture("career", "x", tracker_path=real, now=AFTERNOON)
    assert victim.read_text() == "mine\n"


@pytest.mark.parametrize("lane", ["Career Meta", "../x", ""])
def test_a_lane_is_a_plain_label(tmp_path: Path, lane: str) -> None:
    with pytest.raises(stamped.StampError, match="lane"):
        stamped.append_capture(lane, "x", tracker_path=tmp_path, now=AFTERNOON)


def test_nothing_is_written_under_a_pinned_clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(clock.ENV, "2026-08-24T12:30:00-04:00")
    with pytest.raises(stamped.StampError, match="pinned"):
        stamped.append_capture("career", "x", tracker_path=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_an_addendum_goes_on_the_report_written_last_not_the_last_by_name(tmp_path: Path) -> None:
    """Two reports on one day: the evening one is the newest whatever its title sorts as."""
    morning = stamped.new_report("pm", "the weekend wire", tracker_path=tmp_path, now=MORNING)
    evening = stamped.new_report("pm", "a late change", tracker_path=tmp_path, now=AFTERNOON.replace(hour=19))
    assert evening.path < morning.path  # by name the morning file sorts last
    done = stamped.append_report("pm", "wrap", tracker_path=tmp_path, now=AFTERNOON.replace(hour=20))
    assert done.path == evening.path


def test_an_addendum_can_name_its_report_and_a_miss_lists_what_exists(tmp_path: Path) -> None:
    morning = stamped.new_report("pm", "the weekend wire", tracker_path=tmp_path, now=MORNING)
    stamped.new_report("pm", "a late change", tracker_path=tmp_path, now=AFTERNOON.replace(hour=19))
    # by its title, by a piece of its file name, in any case
    for to in ("The weekend wire", "weekend-wire", morning.path.rsplit("/", 1)[-1]):
        done = stamped.append_report("pm", "x", tracker_path=tmp_path, to=to, now=AFTERNOON)
        assert done.path == morning.path
    with pytest.raises(stamped.StampError, match="no pm report matches") as miss:
        stamped.append_report("pm", "x", tracker_path=tmp_path, to="the ledger", now=AFTERNOON)
    assert "a-late-change" in str(miss.value) and "the-weekend-wire" in str(miss.value)
    with pytest.raises(stamped.StampError, match="2 pm reports match"):
        stamped.append_report("pm", "x", tracker_path=tmp_path, to="2026-12-04", now=AFTERNOON)
