"""Układ Kalkulatora: brak poziomego przewijania strony i ucinania tekstu w typowych szerokościach okna (telefon, tablet, laptop)."""
import re

OVERFLOW_JS = """() => {
  const vw = window.innerWidth, bad = [];
  const scrollParent = (e) => { for (let p = e.parentElement; p; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll') return p; } return null; };
  document.querySelectorAll('body *').forEach((e) => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (!r.width || !r.height || s.visibility === 'hidden' || s.display === 'none' || e.closest('.leaflet-container')) return;
    if (e.children.length === 0 && (e.innerText || '').trim() && (r.right > vw + 2 || r.left < -2) && !scrollParent(e))
      bad.push('poza ekranem: ' + e.tagName + ' ' + (e.innerText || '').trim().slice(0, 40));
    if (e.tagName === 'TH' && e.scrollWidth > e.clientWidth + 1)                 // nagłówek tabeli nie może być ucięty
      bad.push('nagłówek ucięty: ' + (e.innerText || '').trim().slice(0, 40));
    if (s.textOverflow === 'ellipsis' && e.scrollWidth > e.clientWidth + 2 && !e.title && !e.closest('[title]'))
      bad.push('tekst ucięty bez podpowiedzi: ' + (e.innerText || '').trim().slice(0, 40));
  });
  if (document.documentElement.scrollWidth > vw + 1) bad.push('przewijanie poziome strony: +' + (document.documentElement.scrollWidth - vw) + ' px');
  return bad;
}"""


def test_workspace_has_no_clipped_text_or_horizontal_scroll(make_stack, browser):
    s = make_stack()
    problems = []
    for w, h in ((1280, 800), (800, 900), (390, 800)):
        ctx = browser.new_context(viewport={"width": w, "height": h})
        ctx.add_init_script("localStorage.setItem('ltl_vehicle','1')")
        p = ctx.new_page()
        p.goto(s.api_url + "/")
        p.wait_for_selector("tr.row-route")

        def check(name):
            p.wait_for_timeout(350)
            problems.extend(f"{w}px {name}: {x}" for x in p.evaluate(OVERFLOW_JS))
        check("lista")
        for tab in ("Zlecenia z wyszukiwania", "Kalendarz", "Mapa", "Archiwum", "Lista"):
            p.locator(".tabs").get_by_role("button", name=tab).click()
            check(tab)
        p.locator("tbody.sec-head button.chev").last.click()                 # sekcja „Zakończone” zwinięta/rozwinięta
        check("sekcje")
        p.locator("tr.row-route").first.get_by_title("Więcej").click()        # okno zakończenia trasy: układ i Esc
        p.get_by_role("button", name="Zakończ trasę (zamroź liczby i zapisz w archiwum)").click()
        p.get_by_role("dialog", name="Zakończ trasę").wait_for()
        check("zakończenie trasy")
        p.keyboard.press("Escape")
        p.get_by_role("dialog", name="Zakończ trasę").wait_for(state="hidden")
        p.locator("tr.row-route").first.get_by_title("Więcej").click()        # okno „Pracuj dalej w Symulatorze”: układ i Esc
        p.get_by_role("button", name=re.compile("Pracuj dalej w Symulatorze")).click()
        p.get_by_role("dialog", name="Pracuj dalej w Symulatorze").wait_for()
        check("pracuj dalej w Symulatorze")
        p.keyboard.press("Escape")
        p.get_by_role("dialog", name="Pracuj dalej w Symulatorze").wait_for(state="hidden")
        p.get_by_title("Szczegóły trasy").first.click()
        p.wait_for_selector(".drawer")
        for t in ("Podsumowanie", "Przebieg trasy", "Dane zleceń", "Ustawienia"):
            p.locator(".drawer-tabs").get_by_role("button", name=t).click()
            check("szuflada " + t)
        p.keyboard.press("Escape")                                         # Esc zamyka szufladę
        p.wait_for_selector(".drawer", state="detached")
        ctx.close()
    assert not problems, "\n".join(problems)
