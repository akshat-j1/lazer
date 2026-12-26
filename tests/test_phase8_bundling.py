from app.acquisition import Download
from app.evidence import select_blocks
from app.main import MAX_OUTLINE
from app.parsing import parse


def test_complementary_bundle_captures_split_multifact_spec():
    html = b"""
    <html><body><article><h1>Transport Protocol</h1>
    <section><h2>4.1 Frame Limits</h2>
      <p>The initial value of MAX_FRAME_BYTES is 16,384 octets.</p>
      <p>The maximum advertised value is 16,777,215 octets.</p>
    </section>
    <section><h2>4.2 Compression Notes</h2>
      <p>Unrelated header table eviction policy.</p>
      <p>More unrelated padding notes about stream weights.</p>
    </section>
    <section><h2>4.3 Error Handling</h2>
      <p>Values outside the MAX_FRAME_BYTES range trigger a FRAME_LIMIT_ERROR connection error.</p>
    </section>
    </article></body></html>
    """
    snap = parse(Download("https://specs.example/proto", "text/html", None, html))
    small = select_blocks("MAX_FRAME_BYTES initial value maximum octets connection error", snap.blocks, 4, bundle_mode="small", budget_tokens=600)
    comp = select_blocks("MAX_FRAME_BYTES initial value maximum octets connection error", snap.blocks, MAX_OUTLINE, bundle_mode="complementary", budget_tokens=600)

    # Small strategy misses at least one split fact at outline[0]; complementary gets ALL 3 facts at outline[0].
    assert not all(fact in small[0].content for fact in ("16,384", "16,777,215", "FRAME_LIMIT_ERROR"))
    assert "16,384" in comp[0].content
    assert "16,777,215" in comp[0].content
    assert "FRAME_LIMIT_ERROR" in comp[0].content
    assert "eviction policy" not in comp[0].content
    assert len(comp) <= 4


def test_complementary_bundle_respects_exact_sentence_requests():
    html = b"""
    <html><body><article><h1>Policy</h1>
    <p>Every operator shall retain logs for 7 years. Parking tags renew annually.</p>
    <p>Totally separate cafeteria notice.</p>
    </article></body></html>
    """
    snap = parse(Download("https://law.example/policy", "text/html", None, html))
    sel = select_blocks("exact sentence operator retain logs 7 years", snap.blocks, 4, bundle_mode="complementary", budget_tokens=600)
    assert "7 years" in sel[0].content
    assert "cafeteria" not in sel[0].content
    assert "Parking tags" not in sel[0].content


def test_complementary_bundle_preserves_legal_rule_exception_and_penalty():
    html = b"""
    <html><body><article><h1>Harbor Safety Code</h1>
    <p>Commercial vessels must file an inspection report by 30 April.</p>
    <p>However, boats under 8 metres are exempt unless transporting batteries.</p>
    <section><h2>Penalties</h2><p>Late filing incurs a penalty of 250 credits per week.</p></section>
    <section><h2>Weather</h2><p>Fog sirens sound every two minutes.</p></section>
    </article></body></html>
    """
    snap = parse(Download("https://law.example/harbor", "text/html", None, html))
    top = select_blocks("inspection report deadline exemption late filing penalty", snap.blocks, MAX_OUTLINE)[0].content
    assert "30 April" in top
    assert "exempt" in top
    assert "250 credits" in top
    assert "Fog sirens" not in top
