# Symulator tras LTL (UmoyaLogis)

Aplikacja Streamlit dla firmy transportowej: wczytuje oferty z giełd (Timocom, Trans.eu), szuka opłacalnych doładunków
LTL (zestaw do 15,6 LDM / 26 t - limity są ustawieniem), liczy trasy po drogach dla ciężarówek (Valhalla), a w osobnym module **Kalkulator** pozwala układać
trasy i warianty dla aut z tabelą kosztów i marży. Interfejs i komunikaty są po polsku; zmienne i komentarze w kodzie też.

## Uruchamianie i testy
- Uruchomienie lokalne: `pip install -r requirements.txt && streamlit run app.py` (trasy: publiczny Valhalla, domyślnie).
- Testy: `pip install -r requirements-dev.txt && python -m pytest tests -q` (ok. 2 min, ponad 300 testów, w tym 24 przypadki porównania Streamlit <-> React z `tests/test_parity_streamlit_react.py`). Muszą przechodzić po każdej zmianie.
- Testy przeglądarkowe (Playwright, prawdziwe procesy Streamlit + API na wolnych portach, tymczasowa baza, atrapa Valhalli): wymagają
  `cd web && npm ci && npm run build` oraz `python -m playwright install chromium`; uruchomienie `python -m pytest -m e2e tests/e2e -q`
  (domyślnie wyłączone w `pytest.ini`). Własna przeglądarka: `PLAYWRIGHT_CHROMIUM_EXECUTABLE`; diagnostyka Streamlita: `E2E_KEEP_LOGS=1`.
  Po zmianach w `web/` lub `api/` uruchom je przed merge. Scenariusze: `tests/e2e/test_react_list.py` (lista, filtry, listy rozwijane,
  widoki, eksport), `test_react_features.py` (punkty, mapa, konflikt), `test_offers_compare.py` (lista zleceń z wyszukiwania, porównanie wariantów),
  `test_route_status.py` (statusy tras, lista wariantów, archiwum), `test_cargo_ui.py` (ciężkie oferty, kolor zysku, edycja zleceń w „Zleceniach z wyszukiwania”), `test_data_quality.py` (jasna czerwień przy zamienionej wadze/LDM i rozładunku przed załadunkiem, przełącznik podglądu rankingu), `test_integration.py` (także tablica Streamlita z przejściem do nowego Symulatora), `test_accounts_e2e.py`, `test_order_database.py` (jedna baza zleceń), `test_simulator_parity_details.py` (parytet: drobne funkcje), `test_layout.py` (brak ucinania tekstu i poziomego przewijania strony przy 1280/800/390 px, Esc zamyka okna).
- Zmienne środowiskowe: `LTL_DB_PATH` (baza SQLite, domyślnie `data/umoyalogis.db`), `LTL_GEOCACHE_PATH`, `VALHALLA_URL`,
  `APP_PASSWORD` (opcjonalne wspólne hasło), `ORS_API_KEY`.
- Test w przeglądarce: Playwright z Chromium; do trasowania bez serwera użyj atrapy `tests/fake_valhalla.py`.

## Kalkulator w React (jedyny Kalkulator - starego panelu w Streamlicie już nie ma)
- **Nazwy modułów (użytkownik widzi)**: **Symulator** = Streamlit, port 8501 (`app.py`, `calculator.py`; wyszukiwanie doładunków) i **Kalkulator** = React + API,
  port 8502 (`web/`, `api/`; układanie tras i warianty; dawniej „Workspace”). Nazwy w kodzie zostają dawne (`calculator.py`, `ltl/workspace.py`, `WorkspaceService`,
  `workspace_url`, `WORKSPACE_PORT/URL`) - nie zmieniaj ich razem z tekstami interfejsu.
- `api/app.py` - FastAPI (port 8502), używa `ltl/ws_service.py` (usługa bez frameworka) i `ltl/ws_eval.py` (wyliczenia wspólne
  ze Streamlitem). Tożsamość: nagłówek `X-User` (kodowany), zakres `scope=group|personal`; wersjonowanie: `version` w body, błąd 409.
- `web/` - React + TypeScript (Vite), tabela `@tanstack/react-table` (drzewo trasa → zlecenia, filtry pod nagłówkami, edycja
  inline), Leaflet. Wygląd ma być jak wzorzec użytkownika (lista „Trasy/Zlecenia”: nagłówki wielkimi literami, filtry
  „Wszystko”, chipy kraj+miejscowość, awatary, odznaki płatności). Kolumny wg `ltl/route_sheet.COLUMNS`.
- Wydajność frontu: widoki z Leaflet/wykresami (`MapTab`, `RouteEditor`, `CompareDialog`) są ładowane leniwie (`React.lazy` w `App.tsx`), API
  kompresuje odpowiedzi (GZip), pliki `/assets` mają `immutable`. Nagłówki tabeli zawijają się po „/" (`<wbr>`), wąskie kolumny
  (<140 px) mają filtr bez ikon; sortuje klik w nagłówek. Nowe okna: zawsze `Esc` w `App.tsx` + test `test_layout.py`.
- Uruchomienie dev: `uvicorn api.app:app --port 8502` oraz `cd web && npm ci && npm run dev` (proxy `/api` na 8502).
  Build: `cd web && npm run build` (API serwi `web/dist`). Testy API: `tests/test_api.py` (TestClient, bez serwera).
- Pula zleceń z Symulatora trafia do bazy (`Store.save_pool`, klucz = nazwa formatu), skąd czyta ją API (`/api/pool`).
- Docker: jeden kontener, dwa procesy (`scripts/start.sh`): Streamlit 8501 + uvicorn 8502 (wspólna baza SQLite).
- **Konta i logowanie** (`ltl/accounts.py`, tabele `users`/`sessions`): hasła scrypt, sesja w ciasteczku `ltl_session` (host-only, więc
  wspólne dla portów 8501 i 8502). Tryby: `open` (brak kont i APP_PASSWORD), `setup` (brak kont, APP_PASSWORD = hasło do założenia
  pierwszego admina), `login`. Logowanie/wylogowanie robi API (`/login`, `/api/logout?next=`); Streamlit czyta ciasteczko przez
  `st.context.cookies` (router `app.py`) i linkuje do API. Konto = `display_name` (podpis i dyspozytor), `username` (klucz planów
  osobistych, casefold), `format_name` (własny format ustawień). Z kontem nagłówek `X-User` jest ignorowany. Dostęp do cudzych planów
  osobistych blokują `_guard_route/_guard_variant`. CLI: `scripts/manage_users.py`.
  **Rejestracja** (`Accounts.register`, `POST /api/register`): tryb w `meta.registration` = `code` (domyślny, gdy jest APP_PASSWORD; kod = APP_PASSWORD, konto
  od razu aktywne), `approval` (domyślny bez APP_PASSWORD; konto z `users.pending=1`, `active=0` do czasu „Zatwierdź” -
  `update_user(active=True)` zdejmuje `pending`; limit `MAX_PENDING`) albo `closed`; administrator zmienia tryb w `AccountsDialog` (`/api/settings/registration`), odrzucenie =
  `DELETE /api/users/{id}/pending`. Rola konta z rejestracji zawsze `user`; niezatwierdzone konto nie loguje się (osobny komunikat).
- **Ustawienia** (`ltl/settings.py`, panel boczny `calculator.py`): osobiste per format (`FORMAT_KEYS`, autozapis w `settings_formats`) i **wspólne dla
  wszystkich kont i formatów** (`GLOBAL_KEYS`: koszty pojazdu, przeprawy, kursy PLN/GBP/CHF + reguły cen szacunkowych; baza `meta.global_settings`,
  `Store.save_global_settings`, sesje wykrywają zmianę po `global_settings_rev`; pierwszy raz przejmują wartości formatu „Domyślny”). Kalkulator bierze je
  przez `runtime.format_values(format, load_global(store))`. Duplikaty: poziom `s_dlevel` (Łagodny / Standard / Mocny / Własny, `DUP_PRESETS`) ustawia
  `s_dpre/s_dgeo2/s_dvar/s_dagg` (w `sanitize`); dokładność `s_ncheck` = 10/20/40. Jeden model odpoczynku tygodniowego: `s_wrest` (h) liczy i harmonogram,
  i koszty (`costs.weekly_rest_days`, pełne doby). Sekcja „Techniczne” (silnik tras, adres Valhalli, klucz ORS) tylko dla administratora lub trybu bez kont.
  Kontrolki w ukrytych sekcjach tracą stan w sesji - dlatego pola szczegółowe duplikatów są zawsze rysowane (wyszarzone dla poziomów gotowych).
- **Symulator w React (w budowie, `/symulator` w aplikacji 8502)** - stopniowe przenoszenie Symulatora ze Streamlita. Przełącznik „Symulator | Kalkulator” w pasku
  (`App.tsx`, adres `/` albo `/symulator`; SPA fallback API). Logika w `ltl/sim_service.py` (`SimService`: ustawienia, `parse`, `analyze`, `search`, mapa wariantu; analiza
  trzymana w pamięci serwera pod `analysis_id`, wygasa -> 410) + `ltl/pipeline.analyze_orders` (cała kwalifikacja zleceń bez UI) + endpointy `api/sim.py` (`/api/sim/*`;
  modele body na poziomie modułu - przy `from __future__ import annotations` FastAPI nie widzi klas lokalnych). Panel ustawień jest **generowany ze schematu**
  `settings.settings_ui()` (etykiety, podpowiedzi, zakresy z `SPEC`, `when` = pole aktywne warunkowo) - nowe ustawienie dopisz tam i w `SPEC`. Front: `web/src/sim/`
  (`SimApp` etapy i przepływ danych, `useSimSettings` autozapis z szkicem, `useWorkspace` stan roboczy, `SettingsPanel`, `DataStage` + `TablesPanel` (zapisane tabele) +
  `HistoryPanel` (historia ofert z edycją ceny zrealizowanej), `OrdersStage` (filtry po kodach/zleceniodawcach, edycja zleceniodawcy/dat/LDM/wagi/km/ceny, ręczne dodawanie, kody bez
  lokalizacji z ręcznymi współrzędnymi, zapis tabeli, CSV), `VariantsStage` + `PointsPanel` (start, data wyjazdu, punkty dodatkowe i własne ładunki), `SimMap` (lazy; szare
  trasy pozostałych wariantów z numerem #), `SendDialog` -> nowa trasa w Kalkulatorze, `ErrorBoundary`). **Zlecenia wariantu w interfejsie idą w kolejności załadunków**
  (`Variant.loading_order()`; JSON wariantu: `order_ids`/`clients`/`estimated_ids`; Streamlit: ranking, nagłówki, „Zlecenia w wariancie”) - klucz wariantu (posortowany zestaw) i `Variant.order_ids` zostają bez zmian;
  w „Przebiegu krok po kroku” (`variant_detail.stop_table`) kolumna „Krok” to **S** dla startu, dalej 1, 2, 3… **Stan roboczy** (wczytane oferty, poprawki, usunięcia, punkty, źródła tekstowe,
  kursy z chwili wczytania) leży na serwerze: `Store.save_sim_workspace` (tabela `meta`, klucz `sim_ws:<format>`, `rev` = wersja zapisu), `/api/sim/workspace`; front zapisuje odroczone (700 ms),
  dokańcza przy `pagehide` (`fetch keepalive`) i przyjmuje zmianę z innej karty po powrocie do okna, jeśli nie ma własnych niezapisanych zmian. **Kursy walut**: `parsers.to_dataframe(keep_fx=True)`
  (tylko wczytanie z React; Streamlit jej nie używa) dokłada kolumny `price_orig` / `price_cur` / `price_auto` (kwota i waluta z oferty oraz cena EUR z chwili wczytania), a `SimService.analyze`
  przelicza po nich ceny PLN/GBP/CHF po **bieżących** kursach (`parsers.reprice_foreign`): zmiana kursu działa od razu, bez ponownego wczytania; cena poprawiona ręcznie (różna od
  `price_auto`) zostaje. Odpowiedź `analyze` ma `repriced` (front zapisuje poprawki w tabeli wczytanych ofert, `useEffect` w `SimApp`) i `summary.fx_legacy` (oferty w walucie wczytane
  dawniej, bez kwoty - tylko dla nich zostaje „Przelicz oferty ponownie”). Zapisane tabele pamiętają te kolumny (`saved_orders`, migracja `ALTER TABLE`, `load_orders(with_fx=True)`).
  Kalkulator dostaje z puli cenę po kursie z chwili analizy i dalej trzyma ją jako EUR. Test: `tests/e2e/test_simulator.py`
  + `tests/test_api.py` (`sim`). **Parytet ze Streamlitem** (Symulator w React ma teraz wszystkie funkcje Streamlita): filtry rankingu (zleceniodawca, tekst, kod pocztowy; brak dopasowania = wszystkie z komunikatem), „Pokaż wszystkie kolumny”, 🏆 baner najlepszego wariantu,
  „Ponów obliczenia” (`recompute` w kluczu zapytania `sim-search`), przypinanie 📌 (`ws.fixed` = zaznaczone, `ws.fixedApplied` = użyte w ostatnim wyszukiwaniu; `search(fixed=...)`: w rankingu LTL tylko te z tabeli LTL, w FTL wszystkie),
  ręczna zmiana składu wariantu (`POST /api/sim/analysis/{aid}/variant` -> `SimService.edit_variant` = `variant_edit.build_variant`; wariant zmienia się **w miejscu**, odpowiedź niesie cały ranking, front wpisuje go przez `setQueryData`, a `ws.manual` = `{kind, ids}` bierze udział w rankingu dopiero przy kolejnym `search(manual=...)`;
  ręczne warianty zostają widoczne także poza `top_n` i gdy są stratne - `SimService._rank(manual_keys)`, znacznik `manual` ✏️), **zlecenia posiadane** (`PointsPanel`, `search(owned=...)` -> `ownpoints.build_owned_orders`, numery `O1…`, obowiązkowe jak własne ładunki),
  szczegóły wariantu (`POST /api/sim/analysis/{aid}/detail` `{kind, key, vias, event, recalc}` -> `SimService.variant_detail`: trasa po drogach **z punktami pośrednimi**, KPI, harmonogram, przeprawy/Szwajcaria, tabela „krok po kroku” = `variant_detail.stop_table`, tabela zleceń z flagami `heavy/swapped/date_issue`),
  **edycja przebiegu na mapie** (`SimMap` z `onVia`, wspólny kod przeciągania `web/src/viaDrag.tsx` z `RouteEditor`; punkty pośrednie w `ws.vias["kind:klucz"]`, `event` = `add_via/move_via/remove_via/reset`, `recalc` = trasa od nowa bez pamięci podręcznej),
  usuwanie zleceń/wariantu (zaznaczone, tylko wariant, wariant ze zleceniami) i selektywne przywracanie, **zapisane rankingi** (`SavedRankings`, `/api/sim/rankings`, `Store.save_ranking`), **diagnostyka kodu pocztowego** (`PostalCheckPanel` w zakładce Dane, `POST /api/sim/geo/check`).
  Stan `search` w pamięci analizy (`a["ctx"]`, `a["searches"]`, `a["n_main"]`) to **ostatnie wyszukiwanie** - zapytania o wariant (`detail`, `variant`, `map`, `ghosts`) dotyczą rankingu z ostatniego `search` (klucz spoza niego daje 410).
  **Pułapki testów**: zdarzenia Playwrighta (np. odpowiedzi zbierane `page.on`) nie dochodzą podczas `time.sleep`, więc `poll` z `conftest` nie nadaje się do czekania na listę z `page.on` - użyj `until(page, ...)` z `test_simulator_parity.py` (`page.wait_for_timeout` w pętli);
  `className` w `pathOptions` linii Leaflet (react-leaflet) nie trafia do elementu, więc grubą linię do łapania w testach wskazuj po `stroke-width='18'` (są też odcinki zerowe - weź najdłuższy). Test: `tests/e2e/test_simulator_parity.py`,
  `tests/test_api.py` (`variant_edit_pins_manual_owned_detail_and_postal_check`). Streamlit zostaje jako drugi interfejs tych samych obliczeń (`pipeline.analyze_orders`, `optimizer`, `variant_edit`).
  **Zafixowane zlecenia** (dawniej „przypięte”; kod nadal `fixed`/`fixedApplied`, kolumna 📌): w edytorze wariantu kolumna „Zafixowane” z odznaką statusu (`web/src/sim/fixed.ts`: `applied` = obowiązkowe w ostatnim rankingu, `pending` = czeka na „Ponów obliczenia”,
  `release` = odfixowane, ale ranking jeszcze je trzyma), **lista „Zafixowane zlecenia” nad rankingiem** (`VariantsStage`, pamiętana w stanie roboczym razem ze statusem - przeżywa F5) i lista „Dodaj zlecenia do tego wariantu” zaczynająca się od grupy „📌 Zafixowane - do wdrożenia”
  (zafixowane, których wariant jeszcze nie ma) + przycisk „Wdróż zafixowane”; Streamlit: te same teksty, zafixowane na początku listy „Dodaj”. Nowe wczytanie ofert czyści zafixowane (numery zleceń są nadawane od nowa), „Dopisz do wczytanych” ich nie rusza.
- **Kalkulator -> Symulator i trasa powrotna** (`WorkspaceService.simulator_seed`, `SimService.apply_seed`, `POST /api/variants/{id}/to-simulator` `{mode, format, return_to}`, `web/src/ToSimDialog.tsx`, `sim/FromCalculatorBanner.tsx`): w menu trasy/wariantu w Kalkulatorze „Pracuj dalej w Symulatorze…” (okno z Esc, test w `test_layout.py`).
  Tryb **`continue`** („Dołóż zlecenia do tej trasy”): zlecenia wariantu (bez anulowanych) idą do stanu roboczego Symulatora jako **zlecenia posiadane** `O1…` (obowiązkowe w każdym wariancie), punkty dodatkowe `W` jako punkty dodatkowe, start = start trasy
  (własny / koniec poprzedniej trasy / baza auta - ustawienie `origin_country/postal` formatu), data wyjazdu = `plan["start_at"]`. Tryb **`return`** („Znajdź trasę powrotną”): start = miejsce ostatniego rozładunku (`ws_eval.end_point`), data = koniec harmonogramu trasy, bez zleceń
  posiadanych, miejsce powrotu = `return_to` albo baza auta (`vehicles.start_*`, a bez niej start trasy). Miejsce powrotu można dodać też w `continue`. `apply_seed` zachowuje wczytane oferty, ale **chowa** te, które są tym samym zleceniem co posiadane (te same kraje i kody załadunku i rozładunku -> `removed`),
  czyści zafixowane / ręczne warianty / punkty pośrednie / usunięte warianty i zapisuje `ws.fromCalculator` (`{mode, route, variant, vehicle, orders, origin, return_to, start_at}` - baner w Symulatorze z przyciskami „Warianty”/„Wczytaj oferty” i „Wróć do Kalkulatora”). Front po odpowiedzi
  unieważnia `sim-ws`/`sim-settings`, usuwa `sim-analyze`/`sim-search`, ustawia zakładkę (`ltl_sim_stage`: `ltl`, a bez wczytanych ofert `dane`) i przełącza moduł. Konto zwykłe pracuje zawsze na własnym formacie (`user["format_name"]`). Uwaga: daty zleceń posiadanych (np. listopad) i ofert z giełdy
  muszą się mieścić w `s_gap` dniach i oknach czasowych, inaczej ranking jest pusty (to nie błąd - patrz opis „punkty posiadane”). **Powrót** (`Stop.kind == "R"`, `order_id == "RETURN"`; `find_best_combinations(end=)`, `_Planner` z węzłem `END`, `SimService.search(end={country, postal})`, `ws.returnTo`, pole „Powrót” w `PointsPanel`):
  po ostatnim rozładunku pojazd wraca **pusty** w to miejsce; odcinek jest w km pustych, kosztach i zysku **każdego** wariantu (kolejność punktów wybiera jak bez powrotu, ale zestawy są oceniane razem z powrotem; limit objazdu liczy się bez niego). Bez `end` wynik jest identyczny jak dotąd (testy `ref_*`).
  Przystanek „R” ma w harmonogramie zerową obsługę (`schedule.specs_for_stops`), w „krok po kroku” to „🏠 Powrót”, w kluczu wariantu ma współrzędne, a `workspace.from_variant` go pomija (do Kalkulatora jadą tylko zlecenia). Streamlit nie ma pola powrotu (`end` domyślnie `None`), ale rysuje „R”.
  Test: `tests/test_cargo_rules.py` (`return_point_*`), `tests/test_api.py` (`variant_goes_from_the_calculator_to_the_simulator_and_returns`), `tests/e2e/test_calc_to_sim.py`.
- **Symulator w React jest podstawowy, Streamlit do usunięcia** (nie dopisuj do `calculator.py` funkcji; zmiany logiki robisz w `ltl/` i React): Streamlit pod adresem 8501 pokazuje tylko tablicę z przejściem do `{WORKSPACE_URL}/symulator` (`app.py`),
  a stary Symulator jest dostępny świadomie pod `?stary=1` (zmienna `LTL_STREAMLIT_LANDING=0` wyłącza tablicę - ustawiają ją testy Streamlita i `parity_runner`). Link w React to „Stary Symulator (Streamlit)”.
  **Formalny parytet**: `PARYTET_SYMULATORA.md` (lista funkcji Streamlita ze statusem i dowodem; jedyna znana luka „odłożone” to wklejanie bloku z Excela do tabeli zleceń) + testy: `tests/test_parity_streamlit_react.py`
  (te same oferty, ustawienia i geokoder `tests/parity_geo.py` przez PRAWDZIWY Streamlit - `streamlit.testing.AppTest` w osobnym procesie `tests/parity_runner.py` - i przez `SimService`; porównuje kwalifikację zleceń i rankingi LTL/FTL; 24 przypadki: dane
  × ustawienia × funkcje; ok. 1 min), `tests/test_parity_static.py` (59 pól ustawień Streamlita istnieje w `settings_ui()` z tymi samymi zakresami), `tests/test_parity_doc.py` (dokument nie rozjeżdża się z testami). **Nowa funkcja w Symulatorze = nowy wiersz w dokumencie**
  albo przypadek w teście dwustronnym. Przed usunięciem Streamlita: kilka dni pracy na React, potem usunąć `calculator.py`, `ltl/ui.py`, `ltl/send_ui.py`, `ltl/mapview.py`, `ltl/map_component/`, testy Streamlita, drugi proces w `scripts/start.sh` i port 8501 (testy parytetu trzeba wtedy zastąpić wzorcami `ref_*`).
- **Jedna baza zleceń** (`ltl/order_db.py`; `Store.order_uid`, `history_patch`, `saved_orders_patch`, `pool_patch_uid`, `workspaces_patch_uid`, `plans_patch_uid`, `log_order_changes`, tabela `order_changes`, kolumny `saved_orders.uid`, `offer_history.edited_at/edited_by`):
  zlecenie ma **stały identyfikator `uid`** = odcisk pierwotnej oferty (`Store._fingerprint`: trasa, data, waga, LDM, cena, zleceniodawca; ten sam co `offer_history.fingerprint`) - nadaje go `SimService.parse` (`assign_uids`; ręcznie dodane dostają losowy `m…`,
  starsze wczytane oferty dostają go przy analizie: `new_uids` w odpowiedzi `analyze`, front zapisuje je w stanie roboczym), przeżywa edycje i wędruje w kolumnie `uid` przez `rows_to_frame`, pulę (`POOL_FIELDS`), zapisane tabele (`UID_COLUMN`, tylko `with_fx=True`) i plany tras (`workspace.ORDER_FIELDS`).
  **Poprawka wartości zlecenia** (`EDIT_FIELDS`: zleceniodawca, miejsca, daty, LDM, waga, cena, dystans) idzie jedną ścieżką `order_db.propagate` do: historii ofert, zapisanych tabel, pul i stanów roboczych WSZYSTKICH formatów oraz planów tras **roboczych i w trakcie**
  (zakończone zamrożone); dziennik: `GET /api/orders/{uid}/changes`. Wywołują ją: tabele Symulatora (`PATCH /api/orders/{uid}`, `origin: "sim"` - własny stan i pulę zmienia ta karta, kolejna analiza), historia ofert (`origin: "history"`), edycje w Kalkulatorze
  (`WorkspaceService.sync_order_lists` -> `_propagate_to_db`, `lists.db` = ile kopii poprawiono). Oferta poprawiona ręcznie **wraca poprawiona** przy ponownym wklejeniu (`SimService.apply_corrections`: po `record_offers`, żeby nie powstał duplikat w historii; notatka „poprawione ręcznie w bazie zleceń”).
  Edytowalne tabele zleceń: Symulator „Zlecenia”, „Zlecenia w wariancie” (`OrdersTable`, `EDIT_COL`), historia ofert (wszystkie pola zlecenia; tylko cena zrealizowana, wynik i notatka zostają w historii), Kalkulator (tabela tras, „Zlecenia z wyszukiwania”). Pola poza `EDIT_FIELDS` (okna godzinowe, typ, opis) zostają w stanie roboczym.
  Test: `tests/test_api.py` (`one_order_database_edits_reach_every_copy_of_the_order`, `corrected_offer_returns_with_its_corrections...`), `tests/e2e/test_order_database.py`.
- **Dodatki Symulatora z przeglądu parytetu**: kolumny „Źródło” i „Typ” (edytowalny) w tabeli zleceń, okna godzinowe i pola szczegółów (pojazdy, nadwozie, dodatki, opis) edytowalne w komórkach (`WindowCell`), „Usuń z tabeli” (trwałe, z potwierdzeniem; „Usuń z wyszukiwania” zostaje odwracalne), „Dalej: najlepsze warianty →”,
  karta „Jak to działa”, wielokrotny wybór w filtrach historii (`MultiPick` w `sim/cells.tsx`), sortowanie rankingu klikiem w nagłówek (`SORT` w `VariantsStage.tsx`), komunikaty FTL z liczbą ofert (`n_ftl_all`, `n_ftl_noprice`), **pasek postępu**: przeglądarka nadaje `progress_id`
  w `analyze`/`search`, serwer trzyma „zrobione/razem” (`SimService.progress_cb`, `GET /api/sim/progress/{id}`), front odpytuje co 400 ms („Kody pocztowe: n/m”, „Trasy po drogach: n/m”). Test: `tests/e2e/test_simulator_parity.py`, `test_simulator_parity_details.py`, `tests/test_api.py` (`long_calculations_report_progress...`).
- **Optymalizacje wyszukiwania (przegląd Symulatora)**: (1) `optimizer.best_routes_triples` liczy kolejności TRÓJEK zleceń naraz w numpy (90 szablonów w porządku DFS, `_dfs_templates`; wybór = pierwsza w porządku DFS o najmniejszym dystansie, dystanse dodawane w tej samej kolejności, więc wynik jest bitowo ten sam co `_best_route`;
  z oknami czasowych `ok` bierze pierwszą dopuszczoną) - to było ok. 55% czasu wyszukiwania; `_seq_profile` liczy zapełnienie naczepy i długości odcinków raz na kolejność, a nie dla każdego dokładanego zlecenia (`_insert(..., pre=)`). Wyszukiwanie: 300 ofert 4,2 -> 2,0 s, 500: 7,1 -> 3,2 s, 800: 13,1 -> 6,2 s.
  Pilnuje tego `tests/test_optimizer_batch.py` (ponad 8 tys. losowych trójek i cały `find_best_combinations` z punktem startu, punktami dodatkowymi i oknami czasowymi: wynik z numpy = wynik z DFS). (2) **Pamięć wyników wyszukiwania** (`SimService._memo`, `MAX_MEMO` = 8, `_search_key`): odcisk ustawień, danych zleceń (bez opisów: `SEARCH_NEUTRAL` - zleceniodawca, uid, opisy, źródło…),
  startu, punktów dodatkowych, obowiązkowych/zafixowanych, usuniętych i ręcznych wariantów, powrotu i harmonogramu; identyczne dane (odświeżenie strony, poprawa nazwy zleceniodawcy) nie liczą wyszukiwania drugi raz, a opisy (`clients`) i tak pochodzą z nowej analizy. **Nie pamiętamy** wyniku z awarii serwera tras (ranking szacunkowy, odcinki liniami prostymi).
  Kolumna wpływająca na ranking NIE może trafić do `SEARCH_NEUTRAL`. (3) Szare linie wariantów (`variant_ghosts`) porównują się z ok. 400 punktami trasy zamiast ze wszystkimi (ok. 13x szybciej, błąd odchylenia ok. 1 km). (4) Historia ofert w React rysuje 150 wierszy naraz („Pokaż więcej”). (5) **Cofnij** w Symulatorze (`undoStack` w `SimApp`, przycisk „Cofnij zmianę …” i Ctrl+Z poza polami tekstowymi, do 10 poprawek): przywrócenie też idzie do jednej bazy zleceń;
  strzałki w górę/dół w rankingu zmieniają wybrany wariant. Test: `tests/test_api.py` (`search_result_is_remembered...`), `tests/e2e/test_order_database.py`.
- **Ranking po F5 (Symulator w React)**: odświeżenie strony nie kasuje rankingu i nie liczy go od nowa, dopóki dane i ustawienia są te same. **Serwer**: `SimService._amemo` (`MAX_AMEMO` = 12, `_analysis_key`) pamięta wynik `analyze` pod odciskiem danych (po przeliczeniu walut i usunięciach), ustawień, reguł cen,
  trybu online, **ręcznie wpisanych współrzędnych** (wpisy `"m"` w cache geokodera - także z innego interfejsu) i daty podmiany lokalnej bazy kodów; trafienie oddaje ten sam wynik pod **nowym `analysis_id`** (każda karta ma własny stan wyszukiwania, `orders`/`use` są współdzielone tylko do odczytu), zapisuje pulę Kalkulatora
  i nie pyta o kody od nowa (misses geokodera nie są trwałe, więc dawniej każdy F5 ponawiał zapytania online o nieznane kody); `repriced`/`new_uids`/`summary.repriced|fx_legacy` liczą się zawsze od przesłanych wierszy (`per_call`), nie z pamięci. `fresh: true` w `POST /api/sim/analyze` wymusza liczenie
  (przycisk „Ponów ustalanie położenia” w React: `freshAnalysis`). Pytania o wariant dla analizy, która nie ma jeszcze wyszukiwania (`_analysis(aid, searched=True)`), dają **410** (przeglądarka ponawia), a nie 500. `MAX_MEMO` = 16, `MAX_ANALYSES` = 16.
  **Przeglądarka**: `web/src/sim/snapshot.ts` zapisuje w `sessionStorage` (per karta i format) migawkę ostatniej analizy i rankingu pod odciskiem danych (`hashOf` po `JSON.stringify` wczytanych ofert, usunięć, ustawień, startu, punktów, zafixowanych, powrotu i ręcznych wariantów); `SimApp` używa jej jako `placeholderData`
  (po F5 tabela jest od razu, serwer potwierdza wynik z pamięci w kilkadziesiąt ms; przy jakiejkolwiek zmianie danych migawka nie pasuje i jest komunikat o liczeniu). Gdy ranking pochodzi z migawki (`search.isPlaceholderData`), `aid` dla `VariantsStage` jest `null` - szczegóły wariantu i mapa pojawiają się po prawdziwym wyniku `search`
  (inaczej pytałyby o analizę bez wyszukiwania). W trakcie liczenia po F5 `VariantsStage` pokazuje „Szukanie…”, a nie „Najpierw wczytaj oferty”. Test: `tests/test_api.py` (`analysis_is_remembered_for_identical_data...`, `analysis_key_changes_with_manual_coordinates...`), `tests/e2e/test_reload_ranking.py` (odpowiedzi serwera wstrzymane `page.route` - ranking widać od razu; po zmianie danych migawka jest pomijana).
- **Mapa Symulatora w React** (`web/src/sim/SimMap.tsx`): pinezki przystanków są numerowane jak „Krok” w „Przebiegu krok po kroku” (S, 1, 2, 3…; przystanki w tym samym miejscu łączą się w „1,2”; punkt dodatkowy ma swój numer, powrót „R”) i leżą **zawsze na wierzchu**
  (`Marker` z `zIndexOffset` 500; podpisy wariantów 300, punkty pośrednie 400); pozostałe warianty to osobne panele `Pane` pod wybraną trasą (najpierw wszystkie obrysy, potem wszystkie linie - jedna nie zakrywa drugiej), cienkie i jasne; dymek odcinka (`data.leg_info` z `sim_service.leg_info`: skąd, dokąd, km, godziny)
  i dymek wariantu (`ghosts[].profit/km/days`, kliknięcie wybiera wariant - `onGhost` -> `setSelKey` w `VariantsStage`), legenda w rogu. Tabele „Zlecenia w wariancie - edycja” i „Zlecenia w wariancie” mają edytowalne komórki (`PlaceDate`: miejsce przez `PlaceEditor` i data; `TextCell`/`NumCell`) zapisywane do jednej bazy zleceń.
  Test: `tests/e2e/test_simulator_map.py` (pinezka nie jest zakryta - `elementFromPoint` po `scroll_into_view_if_needed`; dymek po najechaniu - punkt na linii z `getPointAtLength`), `tests/test_api.py` (`map_data_describes_legs_and_other_variants...`).
- **Mapa Kalkulatora pokazuje jedną trasę** (`MapTab.tsx`, lista „Trasa na mapie”; domyślnie ostatnio otwarta w tabeli - `mapRoute` w `App.tsx`, inaczej pierwsza): linie kilku tras nachodziły na siebie. Przycisk „Edytuj drogi na mapie” dotyczy pokazanej trasy. Test: `tests/e2e/test_calc_to_sim.py`.
  Kwalifikację zleceń (ceny, zestaw, duplikaty, położenie, limit szacunku) robi **jedna funkcja `pipeline.analyze_orders`** - używają jej Streamlit (z buforowanymi
  `classify=`/`geo_dups=`) i API; `tests/ref_analysis.py` to wzorzec dawnego kodu, a `test_shared_analysis_matches_the_original_streamlit_logic` pilnuje równoważności.
- **„Znajdź na Trans.eu”** (`web/src/sim/transeu.ts`, `TranseuDialog.tsx`; przycisk lupy w wierszu zlecenia i „Znajdź na Trans.eu” w szczegółach wariantu): skopiowana karta oferty
  z Trans.eu nie ma numeru ani linku, więc zlecenie wyszukuje się po kryteriach formularza giełdy - kraj + kod (i miejscowość) załadunku i rozładunku, data/okno załadunku - plus
  cechy do rozpoznania (waga, LDM, km, cena). Każde kryterium ma „Kopiuj”, jest też „Szerzej” (sam początek kodu, np. `FR 77`, `GB G1`) i „Kopiuj wszystkie” (jedna linia na zlecenie).
  Kopiowanie działa także po zwykłym http (serwer biurowy, adres IP): bez `navigator.clipboard` używa ukrytego pola i `execCommand`. Opcjonalny **szablon adresu** wyszukiwania
  (`s_transeu_url`, ustawienie wspólne, tylko http/https, zmienia go wyłącznie administrator w „Techniczne”; podstawienia `{from_country} {from_postal} {from_city} {to_country}
  {to_postal} {to_city} {date_from} {date_to}`) włącza przycisk „Otwórz na Trans.eu” - bez szablonu go nie ma (adresów wyszukiwania Trans.eu nie ma w publicznej dokumentacji).
- **Szybka praca w Kalkulatorze** (`web/src/dnd.ts`, `RoutesTable.tsx`, `OffersTab.tsx`, `StopsPanel.tsx`, `ShortcutsDialog.tsx`, `App.tsx`): **przeciąganie** natywnym HTML5 (bez bibliotek) za uchwyt ⠿:
  zlecenie na inną trasę = przeniesienie (`POST /api/variants/{id}/orders/{oid}/move`, atomowo `Store.save_variants`, oddaje dawne miejsce `at`), zlecenia z puli („Zlecenia z wyszukiwania”)
  na kartę trasy w panelu po prawej = dodanie (zaznaczone jadą razem), trasa na trasę = kolejność (`POST /api/routes/{id}/reorder`, tylko bez sortowania/filtrów), pływający pasek „Nowa trasa”
  przy przeciąganiu, wiersze punktów w szufladzie. **Pułapki**: bieżący ładunek czytaj `getDrag()` (nie ze stanu - `dragover` bywa szybszy niż rerender), a rerender po `dragstart` odkładaj
  (`setTimeout`), bo zmiana DOM w jego trakcie przerywa przeciąganie w Chromium; pasek „Nowa trasa” nie może przesuwać układu. **Cofnij** (przycisk w komunikacie i Ctrl+Z, stos do 10): dodanie
  z puli, usunięcie zlecenia (`DELETE .../orders/{oid}` zwraca `removed`, „Cofnij” dodaje je przez `manual`), przeniesienie (z `at`), kolejność tras i punktów (odwrócona permutacja `undoOrder`).
  Wersje do odwróceń: `verOf`/`setVer` (świeżo z odpowiedzi serwera, nie ze starej listy). **Skróty**: `?` pomoc, `/` szukaj (`globalFilter` tabeli), `N` nowa trasa, `A` dodaj zlecenie, `1`-`5` zakładki,
  poza polami tekstowymi. Test: `tests/e2e/test_kalkulator_dnd.py` (Playwright `drag_to` wysyła zdarzenia bardzo szybko - dobry test odporności).
- **Edycje zleceń wracają na listę zleceń** (`WorkspaceService.sync_order_lists`, `edit_orders_synced`, `update_order_data`): zmiana wspólnych pól zlecenia w Kalkulatorze (`LIST_FIELDS`: zleceniodawca, cena, LDM,
  waga, dystans, daty, kraje/kody/miejscowości) zapisuje się na stałe w puli („Zlecenia z wyszukiwania”, z ceną „oferta”, współrzędnymi i zyskiem pojedynczego zlecenia przeliczonymi) i we wczytanych ofertach stanu
  roboczego Symulatora (`base` w `sim_ws:<format>`, nowy `rev`, więc otwarty Symulator przyjmie zmianę po powrocie do okna). Lista = format zapisany w zleceniu (`pool_fmt`, ustawiany przy dodawaniu z puli/wysyłce
  z Symulatora; dla starszych zleceń bieżący format), a wiersz musi mieć **ten sam numer i te same kody sprzed zmiany** (`Store.patch_pool_order` / `patch_sim_workspace_order`) - numery zleceń powtarzają się między
  wczytaniami ofert. Dyspozytor, płatności, dodatkowe wynagrodzenie, anulowanie i uwaga zostają tylko w Kalkulatorze. API: `PATCH .../orders` ma `format`, odpowiedzi mają `lists`. Test: `tests/test_api.py`
  (`order_edits_in_the_calculator_are_saved_permanently...`), `tests/e2e/test_order_lists.py`.
- **„Dodaj zlecenie”: wklejanie z giełdy** (`AddDialog.tsx`, zakładka „Wklej z giełdy”; `POST /api/orders/parse` -> `WorkspaceService.parse_exchange_text`; parser `ltl/parsers.py`, `RawOrder.pay_term_days`): tekst
  skopiowany z Timocom (wiersze) albo Trans.eu (bloki, karty) jest czytany w całości (kody, miejscowości, daty i okna godzinowe, waga, LDM, km, cena po bieżących kursach, zleceniodawca, FTL/LTL, pojazd, nadwozie,
  dodatki, opis, termin płatności z karty), trafia do formularza (wspólnego z „Ręcznie”: dodatkowo km, termin płatności, uwaga, opis, okna), a brakujące (`missing`: zleceniodawca, fracht, daty) są podświetlone
  („dopisz”). Kilka ofert w tekście = wybór. **Ctrl+V poza polami** (`App.tsx`) otwiera okno z wklejoną ofertą, ale tylko gdy parser ją rozpozna. Numeru z giełdy nie przenosimy (zlecenie dostaje M1, M2…). Test:
  `tests/test_api.py` (`exchange_offer_is_read...`), `tests/e2e/test_exchange_paste.py`.
- **Statusy tras i archiwum** (`routes.status` = `draft` / `active` / `done`, UI: **Robocze / W trakcie / Zakończone**; `ltl/storage.py`, `ltl/archive.py`, `ws_service.py`, `web/src/RoutesTable.tsx`, `StatusDialog.tsx`, `ArchiveTab.tsx`):
  **Lista** (po wyborze auta) to trzy sekcje jednej tabeli - robocze u góry (białe, jak dotąd), w trakcie (jasna zieleń), zakończone (ciemniejsza zieleń, zwinięte domyślnie, zapamiętane w `localStorage` `ltl_sections`);
  wspólne kolumny, filtry, sortowanie i widoki, ale każda sekcja ma własną tabelę react-table (`Section` w `RoutesTable.tsx`, wspólny nagłówek to tabela bez wierszy), stronicowanie i rozwinięcia (`rows.defaultExpanded`; ręczne
  zmiany w `toggled` po id wiersza). **Trasa robocza**: po rozwinięciu wiersz „Warianty trasy” (`row-vhead`: **Porównaj warianty** zaraz pod trasą, „Nowy wariant (kopia wybranego)”, „Pusty wariant”), potem wiersze wariantów
  (`row-variant`: ⭐ = wybrany, **nazwa edytowana w komórce** - `PUT /api/variants/{id}/label` bez wersji planu, więc `variant_sheet` nadpisuje `label` świeżą wartością z bazy mimo pamięci arkuszy) i ich zlecenia; arkusze
  niewybranych wariantów dochodzą z `GET /api/routes/{id}/compare` (`useQueries` w `App.tsx`, wiersz pokazuje „liczenie…”, dopóki ich nie ma). **W trakcie / zakończona**: jeden wariant (wybrany), zlecenia od razu pod wierszem trasy,
  reszta wariantów jest **schowana, nie usunięta** (`variants_hidden`; wracają po cofnięciu do roboczych). Przejścia (`POST /api/routes/{id}/status` `{status, variant_id?, force?}`; w wierszu ▶ rozpocznij, ✓ zakończ, ↺ wznów; menu „Więcej”):
  draft -> active (`start_route`, wybór wariantu, pusta trasa odrzucona), active/draft -> done (`finish_route`), done -> active/draft (`reopen_route`, trasa wypada z archiwum), active -> draft. `Store.set_route_status/finish_route` są atomowe
  (`StatusConflict` przy zmienionym statusie), trasa po zmianie statusu ląduje na końcu swojej grupy (`seq`).
  **Kolejność jazdy auta** (`CHAIN_ORDER`, `Store.list_routes`): zakończone -> w trakcie -> robocze, w grupie wg `seq`; na niej opiera się start kolejnej trasy (koniec poprzedniej), niezależnie od kolejności na ekranie.
  Kolejność tras (`move`/`reorder`) działa tylko w obrębie statusu (`reorder_route` liczy indeks wśród tras o tym samym statusie). **Blokady** (`WorkspaceService.check_editable`, wyjątek `Locked` -> 409 `code: "locked"`): zakończona jest
  zamrożona (zmieniają się tylko `arch.DONE_EDITABLE` = status i termin płatności, dyspozytor, uwaga zlecenia - w komórkach tabeli; reszta komórek jest tylko do odczytu), w trasie w trakcie edytuje się tylko wybrany wariant, warianty
  dodaje/usuwa/wybiera się tylko w roboczej (`add_variant`, `delete_variant`, `activate_variant`; `Store.add_variant` też odmawia), zakończonej nie usuwa się (najpierw „Wznów”). Nowe miejsca zapisu planu zawsze przez `edit_variant`.
  **Zamrożona migawka**: `finish_route` liczy arkusz wariantu ostatni raz (start wg poprzednio zakończonych tras) i zapisuje `sheet` + `plan` w `archive_routes`; `fleet()` pomija zakończone, `done_routes` / `GET /api/vehicles/{vid}/done` czytają migawki
  (bez Valhalli i bez wpływu późniejszych zmian stawek), `variant_sheet` zakończonej też oddaje migawkę; poprawka płatności zakończonej trasy (`_sync_done`) nanosi zmianę na migawkę (`archive.patch_payments`) i archiwum. Gdy trasy nie dało się
  wyznaczyć po drogach (odcinki linią prostą / brak danych), zakończenie wymaga potwierdzenia (`NeedsForce` -> 409 `code: "routing"`, przycisk „Zakończ mimo to”, `routing_ok = 0` w archiwum). Zakończone nie wchodzą do `used_order_ids`
  (numery zleceń powtarzają się między wczytaniami ofert), `routes_overview` liczy `n_routes` (robocze + w trakcie) i `n_done` osobno, Excel auta zawiera też zakończone (kolumna „Status” w „Podsumowaniu”, w CSV widoku status jest ostatnią kolumną).
  **Archiwum** (do dalszych analiz; tabele `archive_routes` = jedna trasa na wiersz z kosztami, km, marżą, założeniami i znacznikami jakości, `archive_orders` = jedno zlecenie na wiersz z kosztem i marżą zlecenia, płatnościami;
  `ltl/archive.py`: `build_record`, `build_orders`, `totals`, eksport): `GET /api/archive?vehicle_id&date_from&date_to&orders` (tryb pracy jak reszta: grupowe / osobiste), `/api/archive/export.xlsx` (arkusze Trasy, Zlecenia, Założenia, Informacje) i
  `/api/archive/export.csv?kind=routes|orders` (średniki, BOM); zakładka **Archiwum** w Kalkulatorze (klawisz 5) z filtrami (auto, daty zakończenia, tekst), sumami i przełącznikiem Trasy/Zlecenia. Wznowienie albo usunięcie trasy kasuje jej wpis.
  Symulator: `SendDialog` ma „Dodaj jako: Nowa trasa / Nowy wariant w trasie X” (`GET /api/vehicles/{vid}/routes?status=draft` - lekka lista bez liczenia), Streamlit (`send_ui`) wysyła tylko do tras roboczych. `selected` w `/fleet` zostaje w API, ale front go
  nie używa (wiersz trasy zawsze pokazuje wariant wybrany ⭐; podgląd innych to wiersze wariantów, „Wybierz wariant” w porównaniu = `POST /routes/{id}/activate`). Testy: `tests/test_route_status.py` (blokady, migawka, archiwum, eksport, łańcuch tras),
  `tests/e2e/test_route_status.py` (sekcje i odcienie, start/zakończ/wznów, lista wariantów, archiwum, wysyłka do istniejącej trasy), `test_layout.py` (sekcje, archiwum, okno zakończenia). Testy przeciągania ustawiają wyższe okno (wiersze wariantów
  wydłużają listę, a cel upuszczenia na dolnej krawędzi okna bywa nieosiągalny dla Playwrighta).
- **Widoki tabeli** (`table_views`, `/api/views`): kolumny, filtry, sortowanie, rozmiar strony zapisane per konto (w trybie otwartym per imię),
  jeden widok startowy. **Eksport**: `GET /api/vehicles/{id}/export.xlsx` (`ltl/export.py`: arkusze „Trasy i zlecenia”, „Podsumowanie”,
  „Płatne odcinki”) i CSV bieżącego widoku po stronie przeglądarki.
- Zmiany wariantu w React idą kolejką z wersją zwracaną przez poprzednią zmianę (`mutate` w `App.tsx`) - nie obchodź jej, bo dwie szybkie
  zmiany tej samej osoby skończą się fałszywym konfliktem 409.
- **Zakładka „Zlecenia z wyszukiwania”** (`OffersTab.tsx`): cała pula z Symulatora (`/api/pool`, tylko oferty spełniające warunki) z filtrami
  i sortowaniem; „Dodaj” jedno kliknięcie do wybranej trasy (przez kolejkę `mutate`) albo do nowej. **Porównanie wariantów**
  (`CompareDialog.tsx`, `GET /api/routes/{id}/compare` = arkusze wszystkich wariantów trasy): tabela z najlepszym/najsłabszym w wierszu,
  zalety i wady, wykresy; otwierane z wiersza „Warianty trasy” (przycisk „Porównaj warianty”), z menu trasy i z panelu szczegółów; „Wybierz wariant” ustawia ⭐ (`/activate`).
- **Edytor przebiegu trasy** (`RouteEditor.tsx`, okno z mapą jednej trasy; otwierany z menu trasy, z panelu „Przebieg trasy” i z zakładki Mapa):
  jak w Symulatorze - przeciągnięcie fragmentu linii na inną drogę dodaje punkt pośredni (`/vias`), po czym trasa i koszty przeliczają się
  od razu; punkty przesuwa się przeciągnięciem, usuwa dwuklikiem/PPM; „Przelicz trasę ponownie” (`POST /variants/{id}/recalc`) czyści
  pamięć podręczną tras (np. po chwilowej awarii Valhalli). Zakładka Mapa to tylko podgląd wszystkich tras.
- **Punkt startowy trasy** (`plan["start"]` = kraj/kod/miejscowość/współrzędne, `plan["start_base"]`, `PUT /api/variants/{id}/start`, panel „Przebieg trasy” w szufladzie):
  kolejność źródeł startu (`workspace.plan_start`): **własny start wariantu** -> **koniec poprzedniej trasy auta** (tam auto stoi; najbliższa poprzednia trasa ze zleceniami,
  `WorkspaceService.prev_end(...)["start"]`, współrzędne z `ws_eval.end_point`) -> **start pojazdu z rejestru** (pierwsza trasa albo `start_base` = „Start z bazy auta”, gdy auto wraca do bazy).
  Ten sam start liczą arkusz (`_build_sheet`), mapa, szuflada (`stops_data`, `start.source` = own/prev/vehicle) i edycja przebiegu (`edit_vias`); klucz pamięci arkuszy zawiera
  start z poprzedniej trasy, więc zmiana jej końca przelicza następne. Dawniej kolejna trasa miała w „Skąd” koniec poprzedniej, ale km i koszty liczono od bazy (dojazd z bazy
  zawyżał koszt); punkty pośrednie pierwszego odcinka zapisane w starych planach dotyczą teraz drogi od końca poprzedniej trasy - w razie dziwnego objazdu użyj „Usuń wszystkie punkty pośrednie” w edytorze przebiegu.
  UI (`StopsPanel`): zwarta linia „Start: … · źródło · Wyjazd: …” z szybkimi przyciskami („Start z bazy auta” itd.), a formularz własnego startu i daty dopiero pod „Zmień start i wyjazd” (test `test_edit_route_start_point_and_departure`).
  **Wysyłka z Symulatora a start**: wariant z ustalonym punktem początkowym (przystanek `S` - Symulator dostał kraj i kod startu pojazdu) trafia do Kalkulatora z **tym samym własnym startem**
  (`workspace.start_of_variant` -> `plan["start"]`, `apply_start`; przystanek `S` nie jest punktem trasy) oraz z ręczną datą wyjazdu (`start_at`, tylko razem z punktem). React: `SendDialog` wysyła
  `start`/`start_at` w `POST /api/variants/{id}/orders` (checkbox „Przenieś punkt początkowy z Symulatora”, domyślnie włączony; współrzędne ustala serwer z kodu - `WorkspaceService.start_point`);
  Streamlit: `send_ui.send_variant_ui(start_at=...)` -> `workspace.from_variant(start_at=...)`. Wariant bez punktu początkowego nie dostaje własnego startu (liczy Kalkulator: koniec poprzedniej
  trasy auta albo baza). Test: `tests/test_ltl.py` (`variant_start_point...`), `tests/test_api.py` (`send_variant_with_start_point...`), `tests/e2e/test_simulator.py`.
  Data wyjazdu z punktu startowego = `plan["start_at"]` = początek trasy; puste = automatycznie (harmonogram). W tabeli „Start/Załadunek” trasy to ta data
  (`build_sheet(depart=...)`). Zmiana startu czyści punkty pośrednie pierwszego odcinka.
- **Linia przerywana na mapie** = odcinek, którego Valhalla nie wyznaczyła (`straight_legs`); powód widać nad mapą w edytorze i w panelu trasy
  (`map_data.error`). `routing._post_snap` po HTTP 400 (typowo 442 „No path could be found" - punkt na wiejskiej drodze z limitem dla
  ciężarówek) próbuje: radius 2 km -> przyciągnięcie do dróg min. tertiary (5 km) -> to samo bez wymiarów/wagi pojazdu; użyta uproszczona
  próba trafia do `Leg.note` / `RouteResult.notes` i jest pokazywana użytkownikowi. Chwilowe 429/502/503/504 są ponawiane; trasy z odcinkami
  liczonymi linią prostą nie zostają w pamięci podręcznej (30 s, arkusze wcale).
- **Kody pocztowe i współrzędne**: `Geocoder.locate` (kolejność): ręczny wpis (`[lat, lon, "m"]` w cache) -> lokalna baza `ltl/postal.py`
  (`PostalDB`, plik `postal_codes.db` obok bazy; budowa `scripts/build_postal_db.py` z GeoNames, `deploy/update_postal_codes.ps1`, start kontenera buduje ją
  sam) -> cache -> zippopotam/Nominatim -> przybliżenie. Każde współrzędne przechodzą `postal.repair/plausible` (prostokąty krajów): wyniki
  online spoza kraju są odrzucane, cache jest czyszczony przy wczytaniu (`cache_report`), `set_manual` rzuca `ValueError`, a
  `ws_eval.heal_coordinates` liczy od nowa zapisane w planie punkty spoza kraju (Dortmund na Antarktydzie). Źródło `"baza"` = dokładne.
  Skrypt budujący nie podmienia bazy, gdy kody kontrolne (`postal.CHECKPOINTS`) odbiegają od właściwych miejsc.
- Funkcje Kalkulatora w React (API): kolejność punktów (`PUT /stops`), punkty dodatkowe (`/waypoints`), punkty pośrednie na mapie
  (`/vias`: add_via/move_via/remove_via/reset), dane zlecenia (`PATCH /orders/{id}/data`), kopiowanie (`/copy`), czyszczenie (`/clear`).

- **Spójność obliczeń (audyt)**: `route_edit.evaluate_route` zwraca `route_days` = dni na trasie (dni pracy z kosztów, przy oknach czasowych nie mniej niż dni kalendarzowe
  z harmonogramu); to ono jest „Dni trasy” w arkuszu (`ws_eval.calendar_days`) i podstawą „Koszt dzienny” - arkusz nigdy nie pokazuje mniej dni, niż zapłacono w kosztach
  (harmonogram z odpoczynkiem 11 h po 9 h pracy mieści 4 doby pracy w 3 kalendarzowych). **Dni czekania (`idle_*`) liczą się tylko przy włączonych oknach czasowych** (`s_win`);
  bez okien harmonogram jest tylko pokazywany, a dni liczone prosto - tak samo jak w optymalizatorze i `ranking.py`. Pamięć podręczna arkuszy (`WorkspaceService.variant_sheet`)
  ma w kluczu pojemność i start pojazdu - nowe dane, od których zależy arkusz, dopisuj do klucza. **Wysyłka z Symulatora** (`SendDialog`) przekazuje kolejność przystanków wariantu
  (`stops` w `POST /api/variants/{id}/orders` -> `workspace.add_orders(sequence=...)`), bez niej zlecenia jadą jedno po drugim (L A, U A, L B, U B), co przy łączeniu ładunków
  wydłuża trasę o setki km. Test: `tests/test_api.py` (`send_variant_keeps_stop_sequence...`, `vehicle_capacity_change...`), `tests/test_ltl.py` (`idle_days_are_charged_only...`).

- **Użyteczność Kalkulatora (przegląd)**: menu w tabeli (wiersz „Więcej”, „Eksport”, „Kolumny”) rysuje `web/src/PopMenu.tsx` w `document.body` - menu wewnątrz komórki
  (`.popover` w `td`) ucina przewijana tabela, a na ekranie dotykowym nie ma `mouseleave`; `PopMenu` zamyka Esc, kliknięcie poza nim i wyjechanie przycisku poza ekran; przy przewijaniu podąża za przyciskiem (zamykanie przy każdym przewinięciu psuło menu na telefonie, bo tabela przewija się po kliknięciu). Układ domyślny
  to teraz 14 **kolumn wyświetlanych** (patrz niżej „Wygląd tabeli tras”), mieszczących się w oknie bez przewijania w bok; „Widok” ma gotowe układy (`PRESETS` w `RoutesTable.tsx`: „Kompaktowy”, „Marża i koszty”, „Płatności”). Arkusz trasy niesie `assumptions` (stawki, z których policzono koszty) i `start` (własny / koniec poprzedniej trasy / baza), a
  „Podsumowanie” w szufladzie je pokazuje. Przyciski wyszarzone muszą mówić dlaczego (`title` + zdanie obok), a kontrolki mają nazwy dla czytników ekranu (`aria-label`: strzałki
  rozwijania, pola edycji w komórkach). Liczba mnoga: `plural` z `format.ts` (zwraca samą formę, liczbę dopisz przed nią). Test: `tests/e2e/test_usability.py`.

- **Wygląd tabeli tras i porządek estetyczny** (`web/src/columns.ts` `DCOLS`/`GROUPS`, `RoutesTable.tsx` `StackCell`, `Cells.tsx` `Breakable`, `styles.css` bloki „TABELA TRAS” i „PORZĄDEK ESTETYCZNY”): tabela ma **kolumny wyświetlane** (`DCOLS`, 14 szt.), z których
  każda składa się z kilku kolumn danych (`parts`, wiersze jedna pod drugą w jednej komórce: np. „Skąd → dokąd” = Skąd ▲ + Dokąd ▼, „Terminy” = start/koniec/dni, „Fracht” = fracht + dodatkowe + anulowane, „Płatność” = status + termin, „Dystans” = km + €/km,
  „Ładunek” = LDM + waga + €/LDM, „Marża”/„Koszt”/„Paliwo · myto”). Kolumny danych (`COLS`, edycja `CellView`, `route_sheet.COLUMNS`, eksport CSV/Excel, archiwum) zostają bez zmian - **„Płatność do” usunięto tylko z tabeli** (termin płatności jest w komórce „Płatność”
  razem ze statusem; w API/Excelu/archiwum kolumny nadal są). Identyfikator widoczności kolumny = nazwa jej głównej kolumny danych, więc stare zapisane widoki działają. Szerokości: `table-layout: fixed`, `<colgroup>`, `width: 100%` i `min-width` = suma (wolne miejsce rozdziela się proporcjonalnie);
  pełny układ mieści się od ok. 1500 px, a **poniżej 1500 px** startowy widok to „Kompaktowy” (kolumny `detail: true` - Płatność, Paliwo · myto, Prom/tunel - ukryte). Nagłówek: pas grup (Trasa / Zlecenie / Rozliczenie / Ładunek / Wynik i koszty, kolor u dołu), etykiety, filtry; `position: sticky` (pas 0 px, etykiety 24 px, filtry 68 px).
  **Poziomy** wyraźnie rozdzielone: trasa (jasne tło, gruba lewa belka, wcięcie 0), wiersz „Warianty trasy” (pasek z przyciskami), wariant (niebieskawe tło, belka, gwiazdka), zlecenie (białe, wcięcie z linią drzewa, kolorowa kropka); legenda nad tabelą (`.legend-rows`); kolory statusów
  (w trakcie / zakończone) przez zmienne CSS (`--rt-route/--rt-variant/--rt-order`) w `.sec-body.st-*`; **tła są na `td`, nie na `tr`** (testy czytają `td`). Kody tras/zleceń łamią się w `-` i `/` przez `<wbr>` (`Breakable`) - **nie używaj znaków zerowej szerokości** (Playwright `inner_text`
  nie znajduje wtedy tekstu); nazwa zleceniodawcy jest ucinana do 2 wierszy (`.clamp2`, cała w podpowiedzi). Pułapka: `inner_text()` stosuje `text-transform`, więc nie dawaj `uppercase` tytułom, które testy porównują (`.sec-title`); nagłówki kolumn (`th`) są wielkimi literami z CSS, więc testy porównują je przez `casefold()`/regex bez wielkości liter. Kwoty w komórce kolumny „money” zawsze przechodzą `fmtMoney`.
  Porządek w całej aplikacji: tokeny `--radius/--shadow-card/--space`, karty z cieniem, nagłówki tabel Symulatora małymi wielkimi literami, ranking bez zawijania (kolumna zleceniodawców ucinana z `…`), wąski pasek filtrów. Okna < 1500 px mają mniejsze marginesy strony. Testy: `tests/e2e/test_react_list.py`
  (`EXPECTED_COLUMNS` = 14 nagłówków), `test_usability.py` (`test_whole_table_fits_and_ready_made_views_work` - `scrollWidth <= clientWidth`), `test_layout.py`, `test_route_status.py` (kolory sekcji z `td`).

- **Narzędzia trasy w Kalkulatorze** (`ltl/route_order.py`, `ws_service.optimize_stops/suggest_orders`, `SuggestDialog.tsx`, `CostsDialog.tsx`, `PlaceEditor.tsx`): **„Optymalizuj trasę”**
  (przycisk w „Przebieg trasy” i pozycja menu trasy; `POST /api/variants/{id}/optimize` tylko PROPONUJE `order` + `version`, front zapisuje przez `PUT /stops` z kontrolą wersji i „Cofnij”): kandydatów daje
  `route_order.best_orders` (macierz: linia prosta x `ROAD_FACTOR`; do 6 zleceń pełne przeszukiwanie z odcinaniem, więcej - lokalne poprawianie; załadunek przed rozładunkiem, limit LDM/t, **punkty
  dodatkowe `W` zostają na swoich pozycjach**), a wybiera `optimize_stops` po prawdziwych trasach (zysk, przy oknach czasowych także mieszczenie się w terminach) - bez poprawy odpowiada „już najlepsza”.
  **„Znajdź doładunek do tej trasy”** (`GET /api/variants/{id}/suggest`): zlecenia z puli (poza już zajętymi na trasach trybu pracy, w limicie objazdu, naczepy i `s_gap` dni od załadunków trasy), najtańsze
  wstawienie L i U w środek kolejności (`route_order.cheapest_insertion`), dla ~10 najlepszych prawdziwy zysk po dołożeniu (`delta_profit`, `add_km`, `worsens_windows`); „Dodaj” = `POST /orders` z
  `insert: {order_id, load_at, unload_at}` (`workspace.insert_order`), z `Cofnij`. **„Koszty…”** (przycisk w nagłówku Kalkulatora): te same pola kosztów i czasu co w Symulatorze (`Field` z `SettingsPanel`,
  `useSimSettings`), autozapis, po zapisie odświeżenie tras/mapy/porównań/podpowiedzi. **Edycja wartości zleceń w tabeli**: LDM, waga, km, daty i miejsca (`Col.data` / `Col.place` w `columns.ts`) zapisują się
  od razu przez `PATCH .../orders/{id}/data` (`ctx.onEditData`: serwer ustala położenie od nowa, czyści punkty pośrednie, trasa się przelicza; „Cofnij” przywraca poprzednie wartości); w Symulatorze
  kody (kraj, kod, miejscowość) edytuje się w tabeli zleceń (`onEditMany` = jedna zmiana, jedno przeliczenie). Testy: `tests/e2e/test_route_tools.py`, `tests/test_ltl.py` (`route_order_*`), `tests/test_api.py` (`optimize_stops`, `suggest_orders`).

- **Wydajność (przegląd)**: zimna lista tras auta (`WorkspaceService.fleet`) liczy trasy **równolegle** (`run_parallel`, `FLEET_WORKERS` = 8): start każdej trasy wynika tylko z planów poprzednich
  (`_end_info`: koniec trasy z `route_sheet.end_of` + `ws_eval.end_point`, pamięć `_end_cache`; trasa bez zleceń nie przesuwa startu), więc arkusze nie czekają na siebie; pulę wątków pomija się, gdy wszystko
  jest w pamięci (odpytywanie co 8 s). Łączną liczbę zapytań do Valhalli ogranicza `routing._REQUESTS` (domyślnie 8, zmienna `LTL_ROUTE_CONCURRENCY` - lokalna Valhalla w Dockerze zniesie więcej niż publiczna).
  Wynik ma być identyczny z liczeniem po kolei - pilnuje tego `test_fleet_parallel_matches_sequential_reference` (wzorzec `tests/ref_fleet.py`). Tak samo równolegle: kandydaci „Optymalizuj trasę”
  (`optimize_stops`, wybór jak po kolei) i warianty w `/compare`. Plan (głęboka kopia) powstaje tylko przy chybieniu pamięci arkuszy; `WsCtx.sig` liczony raz. **Geokoder**: `save()` jest pod blokadą
  i zapisuje atomowo (wiele wątków), a wątki czekające w kolejce do Nominatim nie pytają, gdy usługę ktoś już wstrzymał. Pomiar (atrapa Valhalli z opóźnieniem 150 ms/zapytanie, 20 tras x 4 zlecenia): zimna lista
  25,9 s -> 9,3 s, ciepła 82 -> ok. 40 ms. **JSON**: ciężkie odpowiedzi (`/fleet`, `/variants/{id}`, `/compare`, `/map`, `/pool`, Symulator `parse/analyze/search/map`) zwracaj przez `api/fastjson.fast_json` -
  dane z usług są już typami JSON, a `jsonable_encoder` FastAPI kosztował ok. 5x więcej niż sam zapis (przy typie spoza JSON helper wraca do zwykłej drogi, wynik ten sam). **Front**: `App` nie może czytać
  `fleet.isFetching` (każde odpytanie przerysowywało całą tabelę dwa razy: ok. 1500 mutacji DOM i długie zadania co 8 s) - wskaźnik „Odświeżanie…” to osobny `FleetFetching` (`useIsFetching`); pola filtrów
  **Odpytywanie**: `Store.list_variants` liczy zlecenia w SQL (`json_array_length`, bez wczytywania planów); zakończone trasy (`["done"]`, ok. 5,5 KB/trasę) odświeżają się tylko po zmianie, która ich dotyczy (`doneDirty` w `App.tsx`), a nie po każdej edycji. Pola filtrów i wyszukiwania w dużych tabelach to `DebouncedInput` (tekst od razu, filtr po 180 ms przerwy, Enter/blur od razu) - bez tego każdy znak przeliczał i przerysowywał całą tabelę (ok. 100 ms).

## Struktura
- `app.py` - tylko router: logowanie kontami (`ltl.accounts`), CSS i jedna strona (`st.navigation` z ukrytym menu). Nie dodawaj tu logiki.
- `calculator.py` - strona **Symulator** (wyszukiwanie doładunków, etapy 1-4 w zakładkach; etap 4 „Warianty i trasa" to ranking + mapa
  w jednej zakładce: wybrany wariant niebieski, pozostałe z tabeli szare i podpisane numerem `#` - `mapview.ghost_routes`).
  Szare trasy mają jasny obrys (widać je, gdy jadą prawie tą samą drogą co wybrana), a podpis `#` stoi tam, gdzie odbiegają od niej.
  **Usuwanie**: `st.session_state["removed"]` (per `analysis["id"]`: `orders`, `variants` = zestaw zleceń `a+b+c`) - usunięte zlecenia
  wylatują z `orders` przed `_classify` (znikają też z puli Kalkulatora), usunięte warianty są odfiltrowywane po `_search` (szukamy o tyle
  więcej kandydatów, ile usunięto); sekcja „Usunięte z wyszukiwania" cofa zmiany. Callbacki `_remove_cb/_restore_cb` dostają `aid` przez `args`.
- **FTL** (`eligibility.is_ftl`): typ „FTL" z oferty albo LDM > `FTL_MIN_LDM` (11,9) - niezależnie od typu z oferty. „Łącz też oferty FTL" (`s_ftl`)
  wyłączone = takie oferty są wykluczone (`exclusion` „FTL"). FTL bez ceny **nie dostaje ceny szacunkowej** (`pricing.apply_price_rules`).
  **Limit szacunku**: cena szacunkowa wchodzi do wariantów tylko, gdy przychód <= `s_estratio` (2,0, ustawienie wspólne) x koszt samego zlecenia, tzn. koszt >= 50% przychodu. Koszt =
  **paliwo + dni pracy + opłaty drogowe** za dystans zlecenia (`costs.operating_cost(..., round_days=False)`, 2 przystanki); **dni pracy proporcjonalnie do godzin (jazda + 2 h/przystanek, dzień = 9 h), minimum jeden dzień, bez zaokrąglania w górę** (`costs.trip_time(round_days=False)`) -
  zlecenie w wariancie dzieli dni auta z innymi, a zaokrąglenie 10,6 h do 2 pełnych dni (430 km) zawyżało koszt i przepuszczało szacunki ok. 4 EUR/km (zgłoszenie T465 FR 54200 -> DE 46562, 8,57 LDM x 200 = 1714 EUR; teraz limit ok. 1270 EUR i szacunek odpada); trasy, Kalkulator i ranking nadal liczą pełne dni (`round_days=True`, domyślnie); przeprawy (prom, Eurotunel, płatne tunele) do kosztu limitu **nie wchodzą**. Dystans = `pipeline.distance_used`
  (z oferty; 0/brak = szacunek z położenia kodów); szacunek bez żadnego dystansu odpada (nie da się go sprawdzić). `pricing.limit_estimates_by_cost` działa po geokodowaniu, nie dotyczy cen z ofert,
  a opis odrzucenia pokazuje rozbicie kosztu. **Duplikaty**: `pipeline.dup_priority` = żywa oferta > **Timocom** (przy duplikacie Timocom + Trans.eu zostaje tylko zlecenie z Timocom) > oferta z ceną z giełdy > cena; oferta z ceną wygrywa z szacunkiem (szacunek nie wypiera prawdziwej ceny, a potem sam wypada przez filtr). Gdy Timocom nie ma ceny, a duplikat z Trans.eu ją ma, `pipeline.adopt_duplicate_prices` (przed klasyfikacją, tylko z `cargo`) przenosi na ofertę z Timocom najwyższą cenę z duplikatów Trans.eu (notatka „cena X EUR z duplikatu Trans.eu T0” w `defaults_used`).
  Pula Kalkulatora (`Store.save_pool`) jest zawsze wynikiem ostatniej analizy, także pustej. Test: `tests/test_ltl.py` (`no_estimated_price_above_the_cost_limit...`, `offer_price_beats_estimate...`), `tests/test_api.py`.
  Ranking: LTL (zakładka 4, bez FTL) i **osobna zakładka 5 „Warianty FTL"** (warianty z co najmniej jednym FTL, `OptimizerParams.allow_single`
  dopuszcza wariant z jednym zleceniem); oba rysuje `render_ranking(tab, kind, ...)` w `calculator.py` (klucze widgetów z sufiksem `kind`, stan
  `ranked` / `ranked_ftl`). Własne ładunki z punktów dodatkowych nie są dzielone na FTL/LTL.
- **Ceny szacunkowe** (`ltl/pricing.py`): oferta bez ceny dostaje cenę wg **krótkiej trasy** (`ShortRule`, ustawienia wspólne `s_sh_*`: do `s_sh_km` = 300 km włącznie, LDM od `s_sh_from` do
  `s_sh_split` (włącznie z dolną, bez górnej) = `s_sh_p1` 300 EUR, od `s_sh_split` do `s_sh_to` 11,9 włącznie = `s_sh_p2` 500 EUR) albo - dalej niż limit, poniżej dolnej granicy LDM
  lub bez reguły - wg **stawek krajów** (`PriceRule`, jak dotąd). Kolejność: krótka trasa pierwsza; FTL nigdy nie dostaje szacunku; `s_est` (osobisty) wyłącza wszystkie szacunki; po wszystkim
  działa jeszcze limit szacunku `s_estratio` (przychód <= 2 x koszt zlecenia). Dystans do progu 300 km = dystans z oferty, a gdy go brak - odległość z położenia kodów (linia prosta x 1,3):
  `apply_price_rules` stosuje regułę tylko dla ofert z dystansem, resztę dopełnia `pipeline.analyze_orders` **drugim przebiegiem** (`short_rule_candidates` -> kody takich ofert trafiają do
  ustalania położenia mimo braku ceny -> `apply_short_rule_by_distance`, z wykluczenia zdejmowany jest tylko powód „bez ceny”). Każdy szacunek ma **opis** `price_note` (skąd cena: dystans i jego
  źródło, przedział LDM, stawka x LDM, minimum reguły) i nazwę reguły `price_rule` - oba są w puli, w planie zlecenia (`price_estimated`, `price_note`, `price_rule` w `workspace.ORDER_FIELDS`;
  ręczna zmiana ceny zdejmuje znacznik) i w eksporcie (żółta komórka z komentarzem). **Wyróżnienie w interfejsie**: `~` przed kwotą, odznaka „szac.”, żółte tło `.est-cell`, nazwa reguły pod ceną,
  opis w `title`, lista reguł nad tabelą zleceń (`summary.est_rules`), ostrzeżenie w szczegółach wariantu (`estimated`, `estimated_revenue`); każde nowe miejsce z ceną musi je mieć. Streamlit: te same
  ustawienia w panelu bocznym (`_short_rule` z `runtime`), `_classify` przyjmuje `short`. Test: `tests/test_ltl.py` (`short_route_*`), `tests/test_api.py`, `tests/e2e/test_estimates.py`.
- **Oferta z ceną poniżej progu = cena szacunkowa** (`s_minprice`, ustawienie wspólne, domyślnie 250 EUR, 0 = wyłączone; `pricing.apply_price_rules(min_offer_eur=...)`, `pipeline.analyze_orders(min_offer_eur=...)`): oferta z ceną
  **poniżej** progu jest traktowana jak oferta bez ceny - dostaje szacunek (reguła krótkiej trasy albo stawka kraju; ten sam opis `price_note`, poprzedzony „Cena z oferty X EUR jest poniżej progu Y EUR - użyto szacunku.”), a cena z oferty zostaje
  w `price_eur` (kolumna „Cena oferty”; `price_used_eur` = szacunek). Gdy szacunku **nie da się policzyć** (FTL, brak pasującej reguły/kabotaż, szacunek poniżej minimum reguły) albo go odrzuci limit kosztów (`limit_estimates_by_cost` - dla takiej oferty
  wraca cena z oferty, bez wykluczenia), a także gdy szacunki są wyłączone (`s_est` osobisty), **zostaje cena z oferty** (dawna oferta bez ceny wypadłaby jako „bez ceny”); szacunek **nigdy nie obniża** niskiej ceny z oferty (gdy jest od niej niższy lub równy, zostaje oferta - przy domyślnych regułach i progu 250 EUR szacunek jest zawsze wyższy: minimum 300 EUR). Drugi przebieg krótkiej trasy (`short_rule_candidates` / `apply_short_rule_by_distance`) obejmuje
  też takie oferty bez dystansu. Streamlit: `_classify(..., min_offer_eur)`. Test: `tests/test_cargo_rules.py` (`test_offer_below_the_threshold...`, `test_low_offer_keeps_its_price...`, `test_analysis_prices_low_offers...`).
- **Ładunek: przelicznik t/LDM, ciężkie oferty, limity zestawu** (`ltl/cargo.py`, `CargoRules`; ustawienia **wspólne** `s_tpl` = 1,75 t na 1 LDM (0 = bez przeliczania), `s_tplwarn` = 1,5 t/LDM, `s_maxldm` = 15,6, `s_maxt` = 26 - grupa „Ładunek i limity naczepy”
  w panelu; `runtime.cargo_rules(values)`, `WsCtx.cargo`, `SimParams.cargo`): (1) **LDM = max(LDM z oferty, tony / 1,75)** - gdy waga nie zgadza się z LDM (na 1 LDM przypada więcej ton), LDM jest przeliczany z wagi; ładunek lekki (LDM większy, niż wynika z wagi) zostaje bez zmian;
  rozbieżność do 2% (`TOLERANCE`) jest „zgodna” (pełna naczepa 24 t / 13,6 LDM = 1,76 t/LDM nie zmienia się na 13,71). Robi to `cargo.apply_cargo_rules` na początku `pipeline.analyze_orders(cargo=...)` (Streamlit i API; dane z przeglądarki, stare zapisane tabele
  i zmiana ustawienia działają od razu, bo dane źródłowe zostają nietknięte): kolumny `ldm_orig` (wartość z oferty, tylko gdy przeliczono), `t_per_ldm`, `heavy`, notatka w `defaults_used` („LDM 3 → 5,71 (waga 10 t ÷ 1,75 t/LDM)”) i **przeliczone LDM zasila dalej wszystko**
  (cena szacunkowa = stawka x LDM, przedziały krótkiej trasy, próg FTL 11,9 LDM, optymalizator). `to_dataframe`/`ownpoints` uzupełniają brakujące LDM albo wagę tym samym przelicznikiem. Kalkulator: `cargo.effective_ldm` przy ręcznym dodaniu zlecenia, edycji wagi/LDM w tabeli tras
  (`update_order_data` zwraca `ldm_recalc`, front pokazuje komunikat, a „Cofnij” przywraca dawny LDM) i edycji w tabeli puli. (2) **Ciężka oferta** (`heavy` = więcej niż `s_tplwarn` t na 1 LDM) **nie jest wykluczana** - tylko zaznaczana jasną czerwienią (`.heavy-cell`, podpowiedź `heavyTitle`) przy wadze i LDM:
  tabela zleceń Symulatora, tabela zleceń wariantu, „Zlecenia z wyszukiwania” (`/api/pool` oddaje `heavy`/`t_per_ldm` liczone z bieżącej normy), tabela tras (`route_sheet.build_sheet(heavy_warn=...)` -> `children[].heavy`); Streamlit: komunikat i `Styler` w tabeli zleceń wariantu. (3) **Limity zestawu** to teraz ustawienie:
  `OptimizerParams.max_ldm/max_weight_t` (domyślnie z `cargo`), `build_extra_points(rules)`, `to_dataframe`/`clean_edited(max_ldm, max_weight_t)`; status „Za duże dla naczepy” jest wyliczany na bieżąco z limitów (`apply_cargo_rules` poprawia też status zapisany przy dawnych limitach).
  Pojazdy w Kalkulatorze mają własne limity (`vehicles.max_ldm/max_weight_t`): nowe dostają 15,6 / 26, a **jednorazowa migracja** (`Store._migrate_vehicle_limits`, znacznik `meta.vehicle_limits_v2`) podnosi pojazdy mające dokładnie dawne domyślne 13,6 / 24; własne wartości zostają.
  Pełna naczepa przy braku wagi i LDM w ofercie nadal = 13,6 LDM / 24 t (`parsers.FULL_TRUCK_*`). Test: `tests/test_cargo_rules.py`, `tests/test_api.py` (`cargo_*`, `heavy_offers_*`, `new_vehicle_limits_*`), `tests/e2e/test_cargo_ui.py`.
- **Kolor zysku w rankingu wariantów**: kolumna „Zysk” ma własny kolor (niebieskawe tło, `.profit-col`; Streamlit: `_profit_styles`), a **na czerwono są tylko wartości ujemne** (zysk i zysk/dzień osobno; zero i plus nie są czerwone). Wariant z cenami szacunkowymi niesie `profit_firm`
  (zysk bez przychodu z szacunków): w tabeli jako mały podpis „bez szac.”, w karcie „Zysk” - czerwony tylko, gdy ujemny, a sam zysk na plusie zostaje niebieski. Streamlit: `ui.cards` ma 6. element krotki (kolor podpisu niezależny od koloru wartości), karta „Zysk” = „accent” (+ „neg” tylko przy ujemnym zysku),
  różnica „vs szacunek” ma własny kolor. **Pułapka CSS**: `.grid td { background: inherit }` ma wyższą swoistość niż pojedyncza klasa - tło komórki ustawiaj selektorem `td.klasa` / `.grid tr td.klasa` (dlatego `.heavy-cell` i `.est-cell` mają takie selektory; wcześniej żółte tło `.est-cell` w tabelach w ogóle się nie pokazywało).
- **Edycja zleceń w tabeli „Zlecenia z wyszukiwania”** (`OffersTab.tsx`, `PATCH /api/pool/orders/{id}` body `{expect: {kraje i kody sprzed zmiany}, fields, format}` -> `WorkspaceService.edit_pool_order`): klik w komórkę (zleceniodawca, miejsca przez `PlaceEditor`, daty, LDM, waga, fracht, km) zapisuje zmianę w puli
  i - przez `sync_order_lists` - na stałe we wczytanych ofertach Symulatora (przeżyje kolejne wyszukiwanie); cena wpisana w tabeli to cena „z oferty” (zdejmuje szacunek), zmiana kodu ustala współrzędne od nowa, a waga większa niż wynika z LDM podnosi LDM (`ldm_recalc` -> komunikat). Zlecenia już dodane do tras są w liście tylko do odczytu
  (edytuje się je w tabeli tras, gdzie edycja komórek działała już wcześniej). Test: `tests/test_api.py` (`pool_orders_are_editable...`), `tests/e2e/test_cargo_ui.py`.
- **Jakość danych ofert i jakość rankingu** (analiza pliku „historia ofert”: 2766 ofert, Timocom i Trans.eu; `ltl/quality.py`, `cargo.looks_swapped`, `schedule.order_windows`, `optimizer`):
  (1) **Rozładunek przed załadunkiem** (w pliku historii tak miało ok. 60% ofert Timocom - **przyczyna: parser Timocom nie znał układu kolumn „data przed miejscem”**, patrz niżej „Parser Timocom”; ostrzeżenie zostaje jako zabezpieczenie dla innych układów i starych zapisanych ofert): oferta **zostaje w zleceniach** (nie jest wykluczana), ale
  `quality.flag_date_issues` (część `pipeline.analyze_orders(cargo=...)`) ustawia `date_issue` i opis w `quality_note`, a w tabelach komórka dat ma jasną czerwień (`.warn-cell`, ten sam odcień co `.heavy-cell`) i
  podpowiedź; `schedule.order_windows` **pomija okno rozładunku, które kończy się przed początkiem okna załadunku** - bez tego przy włączonych oknach czasowych (`s_win`) takie zlecenie nie wchodziło do żadnego wariantu (bez ostrzeżenia).
  (2) **Zamieniona waga i LDM** (Timocom: „24 LDM / 13,6 t” zamiast „13,6 LDM / 24 t”; to samo źródło błędu co wyżej - kolumny rozpoznawane po pozycji, `parsers._resolve_loose`): `cargo.apply_cargo_rules` zamienia je miejscami, gdy LDM jest ponad limit zestawu, a waga
  mieści się w limicie LDM i stary LDM w limicie wagi (`looks_swapped`), ustawia `swapped`, notatkę w `defaults_used` i `quality_note`; wspólne ustawienie `s_swapfix` (domyślnie włączone; panel „Ładunek i limity naczepy”, Streamlit: pole w panelu) wyłącza to
  (oferta zostaje wtedy „Za duża dla naczepy”). Pula Kalkulatora zapisuje `swapped` (`Store.POOL_FIELDS`), a `/api/pool` i `edit_pool_order` doliczają `date_issue`/`quality_note` na bieżąco (`quality.annotate_row`; ręczna zmiana wagi/LDM albo daty zdejmuje ostrzeżenie).
  Tabele: Symulator (zlecenia, zlecenia wariantu), Kalkulator („Zlecenia z wyszukiwania”), Streamlit (komunikaty + `_heavy_styles`). `flag_date_issues` działa tylko z `cargo` (bez niego tabela jest identyczna jak we wzorcu `ref_analysis`).
  (3) **Limit kandydatów** `OptimizerParams.candidate_limit` = **1000** (było 300): optymalizator zachowuje tyle ofert o najwyższej cenie za km; przy 300 odpadały dobre doładunki o niskiej cenie za km (np. mały ładunek po drodze - 7 z 10 najlepszych
  wariantów FTL w przykładowych danych miało pominięte zlecenie, 20. wariant 925 zamiast 1341 EUR). Koszt: wyszukiwanie ok. 10 s zamiast 1 s przy ~1000 ofertach (`compat_limit`/`beam_width` nie miały wpływu na wynik).
  (4) **Zapora bliźniaków** w wariancie (`find_best_combinations`, `twin`): dwa zlecenia o obu końcach w promieniu `dup_radius_km` (ustawienie „zapora w wariancie”, 0 = wyłączona) i identycznej wadze, LDM i cenie **nie jadą razem niezależnie od dat**
  (to zwykle jedna oferta wystawiona na kilka dni; wcześniej zapora wymagała zgodnych dat, więc przychód liczył się podwójnie - 7 z 20 najlepszych wariantów LTL). Poziom duplikatów „Mocny” tego nie naprawiał.
  (5) **Podgląd rankingu „bez szacunków”** (tylko widok, niczego nie przelicza): `SimService.search` zwraca w `ltl`/`ftl` obok `variants` (pierwsze `s_topn`, jak dotąd) listę `more` = pozostałe warianty sprawdzone na drogach
  (`rank_by_real_routes` dostaje wszystkie `n_check` kandydatów; `_rank` nie obcina); React: przełącznik w nagłówku tabeli (`VariantsStage`: „Zysk z szacunkami” / „Zysk bez szacunków” = wszystkie sprawdzone wg `profit_firm ?? profit` /
  „Tylko ceny z ofert” = bez żadnej ceny szacunkowej i z dodatnim zyskiem; `rankView`), Streamlit: `st.radio` „Podgląd rankingu” + kolumna „Zysk bez szac.”. Szare linie na mapie nadal tylko dla głównej tabeli (`a["n_main"]`). Liczbę sprawdzonych wariantów zmienia „Dokładność” (10/20/40).
  (6) **Historia ofert zapisuje okna** załadunku i rozładunku (`offer_history.load_from/load_to/unload_from/unload_to`, migracja `ALTER TABLE`; ponowne widzenie oferty uzupełnia brakujące okna, nie nadpisuje): są w eksporcie CSV, a `ingest._export_frame`
  wczytuje je z powrotem (`format="ISO8601"` - mieszane godziny z sekundami i bez nie znikają po cichu), więc okna działają też w regułach duplikatów po wczytaniu pliku historii.
  Test: `tests/test_cargo_rules.py` (`swapped_*`, `unload_before_load_*`), `tests/test_ltl.py` (`twin_offers_*`, `candidate_limit_*`, `history_keeps_load_windows_*`), `tests/test_api.py` (`data_quality_flags_*`, `search_returns_all_checked_variants_*`),
  `tests/e2e/test_data_quality.py`. Nie zrobione celowo: ostrzeżenie przy wadze/LDM bliskich zera (0,01 - podejrzane rekordy jadą „za darmo” w wielu wariantach).
- **Parser Timocom (układ „data przed miejscem”)**: kopia z Timocom z jednym polem w linii ma w ofercie kolumny wybrane przez użytkownika; znane są dwa układy. Starszy (`_parse_timocom_record`): `firma, miejsce, data, miejsce, data, waga, LDM, nadwozie, km, cena, n/m, opis pojazdu, Nie`.
  **Nowszy** (`_parse_timocom_record_dates_first`, wybierany, gdy przed pierwszym krajem stoi data): `firma, [ocena „4,9” / „–”], data załadunku [+n], kraj, kod, miejscowość, data rozładunku [+n], kraj, kod, miejscowość, km, cena, n/m, **LDM, waga**, nadwozie, [dodatki], Nie`
  (data stoi PRZED swoim miejscem, LDM przed wagą; „+n” = okno n dni; rok z daty „dd.mm” jest najbliższy dzisiejszej, więc oferta na styczeń wklejona w grudniu dostaje następny rok - `_tc_date_year`). `_is_timocom_vertical` rozpoznaje oba układy (po „n/m” w ciągu 6 linii stoi „Nie”/„Tak”); bez tego
  nowszy układ szedł ogólną ścieżką: klientem było „Nie”, data załadunku brała się z rozładunku, a „data rozładunku” z następnej oferty (stąd rozładunek przed załadunkiem w ok. 60% ofert Timocom), LDM i waga były zamienione (24 LDM / 13,6 t). Oferty już zapisane w historii/tabelach mają stare, błędne wartości
  (nie da się ich odczytać od nowa - brak tekstu źródłowego), więc zabezpieczenia z poprzedniego punktu (ostrzeżenie o datach, zamiana wagi i LDM) zostają; nowo wklejone oferty są czytane poprawnie. Test: `tests/test_ltl.py` (`timocom_uklad_data_przed_miejscem...`), dane `tests/data/timocom_data_przed_miejscem.txt` (prawdziwa kopia z Timocom, 14 ofert).
- **Poprawki z użytkowania (kierowca, wspólna dniówka, edycja wariantu, F5)** - Kalkulator i Symulator:
  (1) **Kierowca trasy** (`drivers` + `routes.driver` + `archive_routes.driver`, migracje `ALTER TABLE`; `Store.list_drivers/add_driver/remove_driver/set_route_driver`; API `GET/POST /api/drivers`, `DELETE /api/drivers/{id}`, `PUT /api/routes/{id}/driver`, lista nazw
  też w `/api/config.drivers`): kolumna **„Kierowca”** w tabeli tras (`route_sheet.COLUMNS`, lista rozwijana tylko w wierszu trasy; `route_fields` dokłada `driver` i `row["Kierowca"]` z tabeli tras, bo arkusz z pamięci jest wspólny), okno „Kierowcy…” w nagłówku
  (`DriversDialog`, Esc zamyka). Usunięcie z listy tylko zdejmuje z wyboru (trasy zachowują nazwę); kierowcę wolno zmienić także po zakończeniu trasy (poprawia też archiwum; w archiwum i eksporcie kolumna „Kierowca”).
  (2) **Jedna dniówka kierowcy, gdy trasy auta stykają się tego samego dnia** (`WorkspaceService.shared_day_credit`, liczone w `_build_sheet`): jeśli koniec poprzedniej trasy auta (data ostatniego rozładunku, `prev["date"]`) = data wyjazdu tej trasy,
  to ta trasa dostaje **ulgę o jedną dniówkę** (`s_day`, np. 300 EUR; nie większą niż jej koszt pracy): `labor`, `total`, `profit` w arkuszu, marży, archiwum i kosztach zleceń są po uldze, `cost["shared_day_credit"]` oddaje kwotę (szuflada pokazuje wyjaśnienie).
  Dwaj **różni** kierowcy wybrani na obu trasach = dwie dniówki (bez ulgi); brak wyboru albo ten sam kierowca (wielkość liter i spacje bez znaczenia) = ulga. Klucz pamięci arkuszy (`_sheet_key`) zawiera kierowców trasy i poprzedniej trasy, a `prev_end` / `fleet` niosą `driver`.
  Test: `tests/test_api.py` (`driver_day_is_charged_once...`), `tests/test_route_status.py` (`driver_is_saved_in_the_archive...`), `tests/e2e/test_drivers.py`.
  (3) **Symulator (Streamlit) - stan roboczy przeżywa F5**: adres strony dostaje znacznik `?w=` (`_ws_token`), a stan (zlecenia z poprawkami `current_orders`, usunięcia `removed`, punkty dodatkowe i posiadane, przypięte zlecenia, ręczne warianty, punkty pośrednie `vias`, data wyjazdu,
  aktywna zakładka) zapisuje `_ws_save` w `meta` pod kluczem `st:<znacznik>` (`Store.save_sim_workspace`, osobno od stanu React `sim_ws:<format>`); `_ws_restore` odtwarza go w nowej sesji (raz) i pokazuje powiadomienie. Nowa karta bez `?w=` zaczyna czysto (stan nie miesza się między osobami),
  „Wyczyść” kasuje zapis, stare stany (>14 dni) czyści `Store.prune_sim_workspaces`. Edytory punktów mają stałą bazę w sesji (`wp_base`, `owned_base`) - edytor Streamlita liczy zmiany względem danych wejściowych, więc ich nie wolno podmieniać w trakcie sesji. Klucz punktów pośrednich używa
  `_stable_hash` (wbudowany `hash` zmienia się po restarcie procesu). Test: `tests/test_ltl.py` (`streamlit_state_survives_page_refresh...`), `tests/e2e/test_streamlit_workspace.py` (prawdziwa przeglądarka: F5, ta sama zakładka, osobny znacznik karty).
  (4) **Punkty posiadane** (`ownpoints.build_owned_orders`, edytor w zakładce „Start i punkty” pod punktami dodatkowymi): zlecenia, które już mamy (klient, załadunek i rozładunek z kodami, LDM/waga - puste = cała naczepa, cena, daty) - numery `O1…`, źródło „Posiadane”,
  jadą w KAŻDYM wariancie jako obowiązkowe (`forced_ids` razem z własnymi ładunkami z punktów dodatkowych), a limit naczepy liczy się razem z nimi. **Przypięte zlecenia** (📌 w tabeli „Zlecenia w wariancie - edycja”): `fixed_pending` (zaznaczone) -> `fixed_applied` (użyte w wyszukiwaniu) dopiero po
  **„🔄 Ponów obliczenia”** (`_recompute_cb`: czyści `ranked`/`ranked_ftl`); przypięte są dopisane do `forced_ids` wyszukiwania (LTL: tylko te z tabeli LTL, FTL: wszystkie), do czasu odznaczenia i ponowienia obliczeń. **Edycja składu wariantu** (pod „Przebiegiem krok po kroku”: tabela z 📌 i „Usuń”, pole „Dodaj”, „Zapisz zmiany”):
  `variant_edit.build_variant` układa trasę dla dowolnego zestawu zleceń tym samym optymalizatorem (limit objazdu, różnicy dat i zapora duplikatów nie obowiązują, limit LDM/t i okna czasowe tak; nie da się = komunikat), wariant zmienia się **w miejscu** w rankingu (bez przestawiania), trafia do
  `manual_variants` (✏️ w tabeli) i po „Ponów obliczenia” bierze udział w rankingu na równi z pozostałymi (zostaje widoczny także poza top N i gdy jest stratny; „Usuń wariant” usuwa też jego ręczną wersję). Własnych/posiadanych zleceń i przypiętych nie da się usunąć z wariantu (najpierw odpiąć).
  Edycja wariantu, przypinanie i zlecenia posiadane działają w obu interfejsach (w React: patrz „Parytet ze Streamlitem”). Test: `tests/test_cargo_rules.py` (`manual_variant_*`, `forced_orders_*`, `owned_orders_*`), `tests/test_ltl.py` (`streamlit_pinned_orders...`, `streamlit_owned_orders...`).
  (5) Drobne: **zysk dodatni w tabeli rankingu jest zielony** (ujemny czerwony; Streamlit `_profit_styles`, React `.profit-col.pos`), kafelek „Zysk” pod mapą nie ma już podpisu „xxx EUR vs szacunek”, „Km pełne / puste” ma pod spodem **sumę km** (Streamlit i szuflada Kalkulatora),
  przy ofercie, która została, widać **„też na” Trans.eu/Timocom** (`pipeline.add_dup_sources` -> kolumna `dup_also`: wykluczone duplikaty ze źródłem i numerem; w React pod numerem zlecenia, w Streamlicie w „Szczegółach” i tabeli zleceń wariantu; tylko z `cargo`).
- Kalkulator to osobna aplikacja: `api/app.py` + `web/` (patrz wyżej). Streamlit zostaje tylko z Symulatorem i linkami do niej.
- `ltl/` - cała logika bez zależności od interfejsu (to ma tak zostać): `optimizer`, `duplicates`, `pipeline`, `routing`,
  `route_edit`, `costs`, `schedule`, `geo`, `ingest`/`parsers`, `storage` (SQLite), `workspace` (model planu),
  `route_sheet` (tabela w układzie arkusza), `runtime` (koszty z formatu ustawień), `export`, `accounts`, `resources`.
- `ltl/ui.py`, `ltl/send_ui.py` (wysyłanie wariantu do Kalkulatora) - warstwa Streamlit. `ltl/map_component/` - komponent mapy Leaflet.
- Dane: SQLite (`vehicles`, `routes`, `variants`, `settings_formats`, historia ofert…). Plany zapisuje się z kontrolą
  wersji (`save_variant(..., expected_version)`, `PlanConflict`) - nie obchodź jej.

## Zasady, które obowiązują w tym projekcie
- **Duplikaty ofert:** te same punkty (kody odbioru i zrzutu, ta sama miejscowość, ewent. ten sam punkt na mapie - promień `s_dgeo2`, domyślnie 10 km)
  = duplikat, **niezależnie od wagi i LDM**. Daty załadunku to okna: wykluczają się tylko rozłączne. Duplikaty łączą się przechodnio
  (grupy, `DupParams.chain`; na mapie wzorzec + dryf do 3 x promień). Opcja `s_dagg` wyłącza miejscowość/okna/grupy. **Zapora w wariancie**
  (`OptimizerParams.dup_radius_km` = `s_dvar`, 50 km): zlecenia o obu końcach w tym promieniu i zgodnych datach nie trafiają do jednego wariantu.
  Raport na zestawie ofert (np. eksport „Historia ofert"): `python scripts/dup_report.py plik.csv [--geo]` (dawne vs nowe wykrywanie, grupy, pary, które przeszły).
  Wzorzec starego zachowania: `DupParams(chain=False, city_match=False, date_windows=False)` (testy porównują z `tests/ref_duplicates.py`).
- **Myto i paliwo wg kraju** (`ltl/countries.py`, `costs.CostParams.toll_by_country` / `fuel_by_country`, ustawienie wspólne `settings.COUNTRY_KEY` = `s_countries`: lista `{cc, toll, fuel}`, `None` = stawka ogólna `s_toll` / `s_fuel`;
  edytor `CountriesEditor` w `SettingsPanel.tsx`, w „Koszty…” i w panelu Symulatora): kilometry trasy w krajach liczy `route_km_by_country` z **kształtu odcinków** (`Leg.shape`, kawałki po 4 km; km skalowane do km serwera tras)
  i **siatki krajów** `ltl/data/country_grid.npz` (0,05°, kraj najbliższej miejscowości GeoNames cities1000, CC BY 4.0; budowa jednorazowa `scripts/build_country_grid.py` - wymaga scipy, aplikacja tylko numpy; błąd granicy kilka km;
  punkty poza siatką = `??` = stawki ogólne). `route_edit.evaluate_route` (jedyna ścieżka tras po drogach: Kalkulator, ranking Symulatora, Streamlit) przekazuje je do `costs.operating_cost(km_by_country=...)`: z tabelą krajów
  myto i paliwo to suma km kraju x stawka kraju, bez tabeli wynik jest identyczny jak dotąd (stawka ogólna x dystans); wynik ma `by_country` (rozbicie `{cc, km, toll, fuel}`), które arkusz trasy niesie jako `by_country`
  (szuflada: „Koszty wg kraju”), a archiwum zapisuje w tabeli `archive_countries` (arkusz „Kraje” w Excelu, CSV `kind=countries`) i w `assumptions.countries`. **Szacunki bez trasy po drogach** (optymalizator wariantów, `pricing`
  limit szacunku, zysk pojedynczego zlecenia, „Znajdź doładunek”) nadal liczą stawką ogólną - ranking jest orientacyjny, a po wyznaczeniu trasy liczby wg krajów mogą się różnić. Tabela jest wspólna (`global_part`, `ctx.sig` zawiera
  `s_countries`, więc zmiana unieważnia pamięć arkuszy); Streamlit nie ma jej edytora, ale używa jej (`_country_rates`) i **przepisuje przy autozapisie** wspólnych ustawień (`s_countries_cur`), żeby jej nie skasować. Tabela startuje pusta
  („Dodaj typowe kraje” dopisuje kraje bez stawek) - stawek nie zgadujemy, bo oficjalne taryfy (np. BALM dla DE) zmieniają się co roku. Test: `tests/test_country_costs.py`, `tests/e2e/test_country_costs.py`.
- **Zlecenie anulowane:** liczy się tylko „dodatkowe wynagrodzenie”, bez frachtu (`workspace.order_revenue`).
- **Marża zlecenia** liczona osobno (przychód minus km zlecenia × średni koszt trasy na km); marża trasy liczy całość.
- **Koszty zlecenia** (`route_sheet.build_sheet`, wiersze zleceń): „Koszt razem”, „Paliwo”, „Opłaty drogowe”, „Prom/tunel” = udział kosztów trasy wg km zlecenia (km zlecenia / km trasy; km z oferty albo szacunek z
  współrzędnych) - ta sama stawka co w marży zlecenia, więc **marża zlecenia = łącznie - koszt razem**; „Koszt dzienny” zlecenia = koszt razem / dni zlecenia (od załadunku do rozładunku). Suma kosztów zleceń
  (`cost.orders_total`) jest zwykle mniejsza od kosztu trasy - reszta to puste km i dojazd (widać je tylko w wierszu trasy; Podsumowanie w szufladzie to wyjaśnia). Brak km zlecenia albo trasy = puste komórki.
  Nagłówki kolumn kosztów mają `hint` (`columns.ts`). Test: `tests/test_ltl.py` (`order_rows_get_their_share...`), `tests/test_api.py`, `tests/e2e/test_usability.py`.
- Zmiany logiki obliczeń zawsze z testem; optymalizacje muszą dawać **te same wyniki** (testy porównują z `tests/ref_*.py`).
- Nazwy plików/gałęzi: gałąź wdrożeniowa to `Optymalizator_tras_LTL_serwer4` (domyślna dla `install.ps1`, **nie zmieniaj**).
  Nowe funkcje na osobnych gałęziach; do `serwer4` merge dopiero na wyraźne polecenie użytkownika. Bez PR, jeśli nie poproszono.

## Pułapki Streamlita (naprawdę nam się zdarzyły)
- Jeśli kiedyś wrócą strony wielostronicowe: Streamlit usuwa stan kontrolek, których bieżąca strona nie rysuje (przed startem skryptu),
  więc wartości trzeba zapamiętywać w zwykłym kluczu sesji (kiedyś robił to moduł `keepstate`, usunięty razem ze starym panelem Workspace).
- Po `st.stop()` nie wolno dotykać `st.session_state` (rzuca ponownie `StopException`).
- Pól w `st.form` nie ma w stanie sesji do czasu wysłania formularza. Przycisków i `data_editor` nie można ustawiać przez
  `session_state`.
- W callbacku (`on_click`) nie czytaj stanu `st.radio` z formatowaniem (bywa tekstem etykiety) - przekaż wartość przez `args`.
- Kontrolki z kluczem nie dostają `value=` razem z ustawieniem w `session_state` (ostrzeżenie Streamlita).
- Klucze edytorów tabel zawierają licznik (`nonce`), żeby po zapisie pokazały świeże dane; klucze formularzy są stałe.
- Edycji komórek `st.data_editor` (canvas) nie da się wiarygodnie sterować Playwrightem - logikę testuj funkcjami.

## Serwer biurowy i skrypty PowerShell (`deploy/`)
- Windows 11, Docker Desktop (WSL2), PowerShell **5.1**: skrypty `*.ps1` tylko w **ASCII** (bez polskich znaków), uwaga na stderr
  poleceń natywnych. Uruchamianie: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force`.
- Kopia zapasowa bazy codziennie 15:30 (`scripts/backup_db.py`). Valhalla: wolumen `umoyalogis_valhalla_data`, mapy
  scalane jednym plikiem (kilka PBF naraz zabija budowę przy pierwszym „Failed tile”). Nie uruchamiaj `install.ps1`,
  gdy trwa budowa map (`add_maps.ps1 -Status`). Szczegóły: `DEPLOY.md`.

## Hooki (`.claude/settings.json`)
- Po edycji pliku `.py` sprawdzana jest składnia, a po edycji `web/src/*.ts(x)` - typy TypeScript (`tsc --noEmit`, gdy jest `node_modules`);
  na koniec tury, jeśli zmieniono kod, odpalane są szybkie testy (`pytest`, bez przeglądarkowych).
- Zablokowana jest edycja plików danych (`*.db`, `data/*.json`, `backups/`, `.env`).
