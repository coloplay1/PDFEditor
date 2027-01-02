"""Small notes in the body should not amplify the weight of a long recipient list."""
import pytest
from foldpdf.word_export import _ems, _even_sizes


@pytest.mark.parametrize("note", [False, True])
@pytest.mark.parametrize("copies", [2, 12])
def test_note_and_copies(note, copies):
    def line(n, text, size):
        width = (_ems(text) * size + .35 * size) / 595
        return dict(nx=.1, ny=.03 * n, nh=.02, nw=width, font_size=size, text=text)

    blocks = [
        line(0, "資訊服務處函", 24),
        line(1, "主旨：各單位設備清查作業自本月起實施，敬請配合。", 16),
        line(2, "說明：請依附件清冊逐項核對設備。", 16),
    ]
    if note:
        blocks.append(line(3, "註：詳如附件。", 10))
    for i in range(copies):
        prefix = "" if i else "正本："
        blocks.append(line(i + 4, prefix + "研發中心、資訊中心、服務中心、管理中心、訓練中心、維運中心", 10))
    _even_sizes(blocks, 595)
    assert blocks[0]["bold"]
    assert not any(block["bold"] for block in blocks[1:])
