"""Pixel diff (spec 0013, AC-4)."""

import io

from PIL import Image

from backend.services.visual_diff import compare, crop_for_triage, image_size


def png(width=200, height=100, color=(255, 255, 255), boxes=()):
    image = Image.new("RGB", (width, height), color)
    for (x, y, w, h, fill) in boxes:
        for i in range(x, x + w):
            for j in range(y, y + h):
                image.putpixel((i, j), fill)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_identical_images_are_unchanged():
    diff = compare(png(), png())
    assert not diff.changed and diff.changed_ratio == 0 and diff.diff_png is None and not diff.size_changed


def test_small_change_below_the_threshold_is_unchanged():
    # 4 of 20000 pixels = 0.02%, under the default 0.1%.
    diff = compare(png(), png(boxes=[(10, 10, 2, 2, (0, 0, 0))]))
    assert not diff.changed and 0 < diff.changed_ratio < 0.001


def test_block_change_is_changed_with_its_region_and_diff_image():
    diff = compare(png(), png(boxes=[(40, 20, 30, 30, (0, 0, 255))]))
    assert diff.changed
    assert abs(diff.changed_ratio - 900 / 20000) < 1e-9
    region = diff.regions[0]
    # Regions snap to 16 px cells and contain the change.
    assert region["x"] <= 40 and region["y"] <= 20
    assert region["x"] + region["width"] >= 70 and region["y"] + region["height"] >= 50
    assert image_size(diff.diff_png) == (200, 100)


def test_anti_aliasing_within_the_tolerance_is_ignored():
    diff = compare(png(), png(color=(250, 250, 250)), pixel_tolerance=16)
    assert not diff.changed and diff.changed_ratio == 0
    assert compare(png(), png(color=(250, 250, 250)), pixel_tolerance=2).changed


def test_size_mismatch_pads_and_counts_the_padding():
    diff = compare(png(200, 100), png(200, 150))
    assert diff.size_changed and diff.changed
    assert (diff.width, diff.height) == (200, 150)
    assert abs(diff.changed_ratio - (200 * 50) / (200 * 150)) < 1e-9


def test_a_change_exactly_at_the_threshold_is_unchanged_and_one_more_pixel_is_changed():
    # covers: AC-4 (CHANGED only when the share is *above* the threshold)
    # 20 of 20000 pixels is exactly 0.1%.
    at = compare(png(), png(boxes=[(10, 10, 5, 4, (0, 0, 0))]), threshold_percent=0.1)
    above = compare(png(), png(boxes=[(10, 10, 5, 4, (0, 0, 0)), (100, 50, 1, 1, (0, 0, 0))]), threshold_percent=0.1)
    assert not at.changed and at.changed_ratio == 20 / 20000
    assert above.changed


def test_a_channel_difference_equal_to_the_tolerance_is_ignored():
    # covers: AC-4 (a pixel changes only when a channel differs by *more than* the tolerance)
    assert compare(png(), png(color=(239, 255, 255)), pixel_tolerance=16).changed_ratio == 0
    assert compare(png(), png(color=(238, 255, 255)), pixel_tolerance=16).changed_ratio == 1


def test_regions_are_capped_and_listed_largest_first():
    # covers: AC-4 (up to max_regions changed regions)
    # Three separate groups of 16 px cells: 1 cell, 2x2 cells, and 3x3 cells.
    current = png(boxes=[
        (0, 0, 10, 10, (0, 0, 0)),
        (48, 0, 30, 30, (0, 0, 0)),
        (112, 48, 40, 40, (0, 0, 0)),
    ])
    diff = compare(png(), current, threshold_percent=0, max_regions=2)
    assert [(r["width"], r["height"]) for r in diff.regions] == [(48, 48), (32, 32)]


def test_no_regions_or_diff_image_for_an_unchanged_page():
    diff = compare(png(), png(boxes=[(0, 0, 1, 1, (0, 0, 0))]))
    assert not diff.changed and diff.regions == [] and diff.diff_png is None


def test_crop_for_triage_cuts_very_tall_images():
    # covers: AC-5 (crops stay bounded so one page never becomes a huge request)
    tall = png(100, 5000)
    assert image_size(crop_for_triage(tall, [], max_width=1024)) == (100, 3072)


def test_crop_for_triage_crops_to_regions_and_downscales():
    big = png(3000, 400)
    cropped = crop_for_triage(big, [{"x": 100, "y": 100, "width": 50, "height": 50}], margin=10)
    assert image_size(cropped) == (70, 70)
    whole = crop_for_triage(big, [], max_width=1024)
    assert image_size(whole)[0] == 1024
