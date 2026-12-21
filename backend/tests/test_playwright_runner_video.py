"""The runner keeps the test page's video, not a scan page's.

The accessibility and visual hooks open extra pages in the test's context, so a
recorded run has several `video` attachments, in the order their saves finished.
"""
from backend.services.playwright_runner import PlaywrightRunner


def _report(attachments: list[dict]) -> dict:
    return {
        "suites": [{
            "specs": [{
                "title": "main",
                "tests": [{"results": [{"status": "passed", "duration": 10, "attachments": attachments}]}],
            }],
        }],
    }


def _video(path: str) -> dict:
    return {"name": "video", "path": path, "contentType": "video/webm"}


def test_keeps_the_test_page_video_when_scan_pages_saved_last():
    # The order a real run with two scan pages produced.
    report = _report([
        _video("C:\\run\\test-results\\test-main\\video.webm"),
        _video("C:\\run\\test-results\\test-main\\video-1.webm"),
        _video("C:\\run\\test-results\\test-main\\video-2.webm"),
    ])

    result = PlaywrightRunner()._parse_report(report, [])

    assert result.video_path == "C:\\run\\test-results\\test-main\\video.webm"


def test_keeps_the_test_page_video_in_any_order():
    report = _report([
        _video("/run/test-results/test-main/video-1.webm"),
        _video("/run/test-results/test-main/video.webm"),
        _video("/run/test-results/test-main/video-2.webm"),
    ])

    assert PlaywrightRunner()._parse_report(report, []).video_path == "/run/test-results/test-main/video.webm"


def test_one_video_or_none():
    one = _report([_video("/run/video.webm")])
    none = _report([{"name": "trace", "path": "/run/trace.zip"}])

    assert PlaywrightRunner()._parse_report(one, []).video_path == "/run/video.webm"
    assert PlaywrightRunner()._parse_report(none, []).video_path is None
