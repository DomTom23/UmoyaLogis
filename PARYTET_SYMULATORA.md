# Parytet Symulatora: Streamlit (`calculator.py`) a React (`/symulator`)

Cel: nowy Symulator w React ma być **podstawowym i jedynym** (Streamlit zostaje tymczasowo, potem do usunięcia). Ten dokument to formalna lista funkcji starego Symulatora
z oceną, czy nowy ją ma, i z **dowodem** (test), a nie samym zapewnieniem. Pilnuje go `tests/test_parity_doc.py` (każdy wskazany test musi istnieć, a każda funkcja ma status).

## Statusy
- **zgodne** - ta sama funkcja i ten sam wynik; dowód w kolumnie „Dowód”.
- **zgodne inaczej** - ta sama funkcja, inna forma (np. okno zamiast tabeli w Streamlicie); wynik ten sam albo lepszy.
- **świadoma różnica** - zachowanie różni się celowo (uzasadnienie w opisie).
- **odłożone** - brak w React; opis, dlaczego i co zrobić.

## Dowody automatyczne (najmocniejsze)
1. `tests/test_parity_streamlit_react.py` - **te same oferty, te same ustawienia i ten sam geokoder** przechodzą przez PRAWDZIWY Streamlit (`streamlit.testing.AppTest`, osobny proces,
   `tests/parity_runner.py`) i przez usługę Symulatora w React (`SimService` = to, co woła API). Porównuje się kwalifikację każdego zlecenia (cena użyta, rodzaj ceny, powód wykluczenia,
   zysk pojedynczego zlecenia, LDM, waga) oraz **rankingi LTL i FTL** (skład, kolejność, zysk, przychód, koszty, dystans, czas). **24 przypadki**: przykład z aplikacji, prawdziwa
   kopia z Timocom (85 ofert) i karty z Trans.eu × ustawienia (okna czasowe, ceny szacunkowe wyłączone, duplikaty „Mocny”, start z bazy, maks. 3 zlecenia, próg tanich ofert, bez
   przeliczania t/LDM) × funkcje (punkt dodatkowy, punkt z własnym ładunkiem, zlecenie posiadane, zafixowane, ręcznie zmieniony wariant). Test jest czuły: po celowym rozjechaniu
   punktu startu po stronie React padają przypadki ze startem.
2. `tests/test_parity_static.py` - każde z **59 pól ustawień** Streamlita (`key="s_…"`) istnieje w schemacie ustawień React, a zakresy liczb są te same.
3. Testy przeglądarkowe React (kolumna „Dowód”) - interakcje, których `AppTest` nie obejmuje (edytor tabeli, mapa, przeciąganie).

## Dane (krok 1)
| ID | Funkcja w Streamlicie | W React | Status | Dowód |
|---|---|---|---|---|
| A1 | Wklejony tekst ofert z Timocom i Trans.eu, format rozpoznawany automatycznie | `DataStage` + `POST /api/sim/parse` | zgodne | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |
| A2 | Pliki txt, csv, tsv, xlsx, xls, kilka naraz, każde źródło może mieć inny format | pole plików w `DataStage` (base64 w API) | zgodne | `tests/e2e/test_simulator_parity_details.py::test_empty_screen_explains_how_it_works_and_a_file_can_be_loaded`, `tests/test_ltl.py::test_ingest_csv_xlsx_and_encodings` |
| A3 | „Ustal położenie kodów pocztowych przez internet” | ustawienie `opt_online` | zgodne | `tests/test_api.py::test_sim_parse_analyze_search_flow` |
| A4 | „Pomiń oferty bez ceny” | `opt_drop` | zgodne | `tests/test_api.py::test_sim_parse_analyze_search_flow` |
| A5 | „Zapisz oferty w historii” (bez duplikatów) | `opt_history`, `Store.record_offers` | zgodne | `tests/test_api.py::test_sim_history_geo_reparse_points_and_ghosts` |
| A6 | „Szukaj doładunków” (zastępuje) i „Dopisz do wczytanych” (zostają poprawki, powtórzenia pomijane, komunikat „Dopisano…”) | dwa przyciski, `note` w odpowiedzi | zgodne | `tests/test_api.py::test_sim_parse_analyze_search_flow` |
| A7 | „Wczytaj przykład”, „Wyczyść” | przyciski w `DataStage` | zgodne | `tests/e2e/test_simulator.py::test_simulator_flow_settings_orders_variants_and_send` |
| A8 | Raport źródeł: ile rozpoznano, powtórzenia z innych źródeł, błąd pliku, wskazówka przy braku rozpoznanych ofert | `report` w `DataStage` | zgodne | `tests/e2e/test_simulator_parity.py::test_real_timocom_paste_in_react_matches_the_parser_and_quality_rules` |
| A9 | „Jak to działa” (cztery kroki) na pustym ekranie | karta w `DataStage` | zgodne | `tests/e2e/test_simulator_parity_details.py::test_empty_screen_explains_how_it_works_and_a_file_can_be_loaded` |
| A10 | Diagnostyka kodu pocztowego (kraj, kod, miejscowość; warianty zapisu; źródło położenia; baza lokalna) | `PostalCheckPanel` | zgodne | `tests/e2e/test_simulator_parity.py::test_route_via_on_map_saved_rankings_and_postal_check` |
| A11 | Zapisane tabele zleceń: zapis (z nadpisaniem), wczytanie, usunięcie z potwierdzeniem | `TablesPanel`, zapis w `OrdersStage` | zgodne | `tests/e2e/test_simulator.py::test_simulator_flow_settings_orders_variants_and_send` |
| A12 | Historia ofert: filtry (zleceniodawca, kraje, daty, kody, wynik, tekst - **wielokrotny wybór**), statystyki (liczba, mediana, EUR/LDM, EUR/km), edycja ceny zrealizowanej, wyniku i notatki, CSV | `HistoryPanel` (wielokrotny wybór dodany przy tym przeglądzie) | zgodne | `tests/e2e/test_simulator_parity_details.py::test_history_filters_allow_several_clients_like_the_streamlit_multiselect`, `tests/e2e/test_simulator.py::test_simulator_tables_history_points_fx_and_ghosts` |
| A13 | Kody bez dokładnej lokalizacji: lista, „Spróbuj ustalić ponownie”, ręczne współrzędne zapamiętywane na stałe | `UnlocatedPanel` | zgodne | `tests/test_api.py::test_sim_history_geo_reparse_points_and_ghosts` |
| A14 | Pasek postępu ustalania położenia kodów | tekst „Kody pocztowe: n/m” z `GET /api/sim/progress/{id}` | zgodne inaczej | `tests/test_api.py::test_long_calculations_report_progress_under_the_browser_id` |

## Zlecenia (krok 2)
| ID | Funkcja w Streamlicie | W React | Status | Dowód |
|---|---|---|---|---|
| B1 | Tabela z edycją komórek: zleceniodawca, miejsca (kraj, kod, miejscowość), daty, LDM, waga, dystans, cena | `OrdersStage` (komórki, `PlaceEditor`) | zgodne | `tests/e2e/test_cargo_ui.py::test_simulator_marks_heavy_orders_and_profit_column_is_red_only_when_negative` |
| B2 | Kolumny „Źródło” i „Typ” (FTL/LTL, edytowalny) | dodane przy tym przeglądzie | zgodne | `tests/e2e/test_simulator_parity_details.py::test_orders_table_has_source_and_type_and_edits_windows_details_and_next_button` |
| B3 | „Pokaż szczegóły ofert”: okna godzinowe załadunku i rozładunku, pojazdy, nadwozie, dodatki, opis - **edytowalne** | `details` + `WindowCell`, pola tekstowe | zgodne | `tests/e2e/test_simulator_parity_details.py::test_orders_table_has_source_and_type_and_edits_windows_details_and_next_button` |
| B4 | Filtry: kod załadunku i rozładunku (początek), zleceniodawcy (wielokrotny wybór), tekst, „Tylko bez ceny”; filtr zmienia tylko widok | filtry nad tabelą + „Pokaż” (wszystkie / w wyszukiwaniu / wykluczone) | zgodne | `tests/e2e/test_simulator.py::test_simulator_flow_settings_orders_variants_and_send` |
| B5 | Karty: wczytane / weszło do wyszukiwania / wykluczone, powody wykluczenia | `sim-cards` + lista powodów | zgodne | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |
| B6 | Ostrzeżenia: ceny szacunkowe (lista reguł), ciężkie oferty, zamienione waga/LDM, rozładunek przed załadunkiem, kurs walut | komunikaty nad tabelą i oznaczenia w komórkach | zgodne | `tests/e2e/test_data_quality.py` |
| B7 | Tabela „Szczegóły”: cena oferty i użyta, rodzaj ceny, reguła i uzasadnienie, powód wykluczenia, „też na”, dystans z oferty i szacowany, zysk samodzielnie | te dane są w komórkach i podpowiedziach tabeli zleceń | zgodne inaczej | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |
| B8 | Dodawanie wierszy w edytorze | „Dodaj zlecenie” (okno) | zgodne inaczej | `tests/e2e/test_simulator_parity.py::test_owned_orders_are_mandatory_in_every_variant` |
| B9 | Usuwanie wiersza w edytorze (trwałe) | „Usuń z tabeli” (z potwierdzeniem) | zgodne | `tests/e2e/test_simulator_parity.py::test_order_can_be_deleted_from_the_table_for_good_or_only_from_the_search` |
| B10 | Usuwanie zleceń z wyszukiwania (odwracalne) i „Przywróć” | „Usuń z wyszukiwania”, „Przywróć wszystkie / zaznaczone” | zgodne | `tests/e2e/test_simulator_parity.py::test_order_can_be_deleted_from_the_table_for_good_or_only_from_the_search` |
| B11 | Zapis tabeli pod nazwą (z nadpisaniem) | pole „Nazwa tabeli” + „Nadpisz” | zgodne | `tests/e2e/test_simulator.py::test_simulator_flow_settings_orders_variants_and_send` |
| B12 | „Dalej: …” między krokami | „Dalej: najlepsze warianty →” (kroki 3 i 4 Streamlita są w React jedną zakładką) | zgodne inaczej | `tests/e2e/test_simulator_parity_details.py::test_orders_table_has_source_and_type_and_edits_windows_details_and_next_button` |
| B13 | Wklejanie zakresu komórek z Excela do tabeli (data_editor) | brak: komórki edytuje się pojedynczo | **odłożone** | - (do zrobienia: wklejanie bloku z Excela do kolumn tabeli zleceń) |

## Start i punkty (krok 3)
| ID | Funkcja w Streamlicie | W React | Status | Dowód |
|---|---|---|---|---|
| C1 | Start pojazdu (kraj i kod) z ostrzeżeniem o niedokładnym położeniu | `PointsPanel` + `origin_note` | zgodne | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |
| C2 | Data i godzina wyjazdu (inaczej: wyjazd automatyczny) | pole „Wyjazd” | zgodne | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |
| C3 | Punkty dodatkowe (obowiązkowe), także z własnym ładunkiem, ceną, datą i miejscem zrzutu | tabela punktów w `PointsPanel` | zgodne | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |
| C4 | Zlecenia posiadane (obowiązkowe w każdym wariancie) | tabela posiadanych | zgodne | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |

## Warianty (kroki 4 i 5)
| ID | Funkcja w Streamlicie | W React | Status | Dowód |
|---|---|---|---|---|
| D1 | Ranking LTL i osobny ranking FTL, kolejność i liczby | `VariantsStage` (dwie zakładki) | zgodne | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |
| D2 | Podgląd rankingu: z szacunkami / bez szacunków / tylko ceny z ofert | przełącznik w nagłówku tabeli | zgodne | `tests/test_api.py::test_search_returns_all_checked_variants_for_the_firm_price_preview` |
| D3 | Filtry rankingu: zleceniodawca, tekst, kod; brak dopasowania = wszystkie | filtry nad tabelą | zgodne | `tests/e2e/test_simulator_parity.py::test_ranking_filters_columns_steps_and_detail_messages` |
| D4 | „Pokaż wszystkie kolumny”, ukrywanie pustych kolumn | przełącznik kolumn | zgodne | `tests/e2e/test_simulator_parity.py::test_ranking_filters_columns_steps_and_detail_messages` |
| D5 | Sortowanie tabeli klikiem w nagłówek | `aria-sort`, trzy stany (malejąco/rosnąco/kolejność rankingu) - dodane przy tym przeglądzie | zgodne | `tests/e2e/test_simulator_parity.py::test_ranking_sorts_by_clicking_a_column_header_like_the_streamlit_table` |
| D6 | Baner najlepszego wariantu 🏆 | `best-banner` | zgodne | `tests/e2e/test_simulator_parity.py::test_ranking_filters_columns_steps_and_detail_messages` |
| D7 | Komunikaty: za mało ofert, wszystkie stratne, silnik tras niedostępny, brak wariantów FTL (z liczbą ofert FTL i FTL bez ceny), okna czasowe | komunikaty w `VariantsStage` | zgodne | `tests/e2e/test_simulator_parity.py::test_ranking_filters_columns_steps_and_detail_messages` |
| D8 | „Ponów obliczenia”, zafixowane (📌) jako obowiązkowe | przycisk + lista „Zafixowane zlecenia” | zgodne | `tests/e2e/test_simulator_parity.py::test_pin_recompute_and_manual_variant_edit_survive_refresh` |
| D9 | Ręczna zmiana składu wariantu (✏️, zostaje w rankingu także poza `top_n` i gdy stratny) | `VariantEditor` | zgodne | `tests/e2e/test_simulator_parity.py::test_pin_recompute_and_manual_variant_edit_survive_refresh` |
| D10 | Usuwanie zleceń lub wariantu z wyszukiwania (3 sposoby) i selektywne przywracanie | panel w szczegółach wariantu i w nagłówku | zgodne | `tests/test_api.py::test_sim_variant_edit_pins_manual_owned_detail_and_postal_check` |
| D11 | Zapisane rankingi (nazwa, nadpisanie, podgląd, usunięcie) | `SavedRankings` | zgodne | `tests/e2e/test_simulator_parity.py::test_route_via_on_map_saved_rankings_and_postal_check` |
| D12 | Mapa: wybrany wariant niebieski, pozostałe szare z numerem `#` (osobne warstwy: obrysy, linie, wybrana trasa, pinezki na wierzchu) | `SimMap` | zgodne | `tests/e2e/test_simulator.py::test_simulator_tables_history_points_fx_and_ghosts`, `tests/e2e/test_simulator_map.py::test_map_pins_are_numbered_on_top_and_route_shows_info_on_hover` |
| D21 | Dymki na mapie: odcinek (skąd, dokąd, km, godziny jazdy), pozostały wariant (skład, zysk, km, czas; kliknięcie wybiera), pinezki numerowane jak w „krok po kroku” i łączone w tym samym miejscu, legenda | `SimMap` (`leg_info`, statystyki w `ghosts`) | zgodne | `tests/test_api.py::test_map_data_describes_legs_and_other_variants_for_hover_tooltips`, `tests/e2e/test_simulator_map.py::test_map_pins_are_numbered_on_top_and_route_shows_info_on_hover` |
| D13 | Edycja przebiegu na mapie (punkty pośrednie: dodaj, przesuń, usuń, od nowa) | `viaDrag.tsx` w `SimMap` | zgodne | `tests/e2e/test_simulator_parity.py::test_route_via_on_map_saved_rankings_and_postal_check` |
| D14 | Karty KPI, harmonogram, rozbicie kosztów, „Km pełne / puste” z sumą, terminy | `VariantDetail` | zgodne | `tests/test_api.py::test_sim_variant_edit_pins_manual_owned_detail_and_postal_check` |
| D15 | Przeprawy: La Manche, prom, tunel w Alpach, Szwajcaria; trasa liczona linią prostą | komunikaty w `VariantDetail` | zgodne | `tests/test_api.py::test_sim_variant_edit_pins_manual_owned_detail_and_postal_check` |
| D16 | Ostrzeżenie o cenach szacunkowych w wariancie (zysk bez szacunków) | w `VariantDetail` | zgodne | `tests/test_api.py::test_sim_short_route_estimates_are_described_and_follow_settings` |
| D17 | „Przebieg krok po kroku” | `StepsTable` | zgodne | `tests/e2e/test_simulator_parity.py::test_ranking_filters_columns_steps_and_detail_messages` |
| D18 | „Zlecenia w wariancie”: tabela z kodami do wyszukania, oznaczenia ciężkich / zamienionych / dat, kolumna „Też na” | `OrdersTable` i tabela edycji wariantu (obie z edycją komórek: zleceniodawca, miejsca, daty, LDM, waga, cena, km) | zgodne | `tests/e2e/test_order_database.py::test_table_edits_in_the_simulator_are_saved_in_the_order_database`, `tests/e2e/test_simulator_map.py::test_variant_panel_tables_allow_editing_orders` |
| D19 | „Wyślij ten wariant do Kalkulatora” (nowa trasa albo nowy wariant w trasie, z kolejnością i punktem startu) | `SendDialog` | zgodne | `tests/e2e/test_simulator.py::test_simulator_flow_settings_orders_variants_and_send` |
| D20 | Pasek postępu liczenia tras po drogach | tekst „Trasy po drogach: n/m” | zgodne inaczej | `tests/test_api.py::test_long_calculations_report_progress_under_the_browser_id` |

## Ustawienia, konta, stan
| ID | Funkcja w Streamlicie | W React | Status | Dowód |
|---|---|---|---|---|
| E1 | Wszystkie 59 pól ustawień (koszty, ceny szacunkowe, ładunek i limity, zestaw, czas i terminy, szukanie, duplikaty, wymiary, techniczne) i ich zakresy | panel generowany ze schematu `settings_ui()` | zgodne | `tests/test_parity_static.py::test_every_streamlit_setting_exists_in_the_react_schema_with_the_same_range` |
| E2 | Formaty ustawień: wybór, utworzenie z bieżących, usunięcie z potwierdzeniem | `SettingsPanel` | zgodne | `tests/test_api.py::test_sim_settings_shared_and_personal` |
| E3 | Reguły cen szacunkowych (tabela) i reguła krótkiej trasy | edytor reguł | zgodne | `tests/test_api.py::test_sim_incomplete_rule_rows_are_kept_in_editor_but_ignored_in_calculations` |
| E4 | „Techniczne (administrator)”: silnik tras, adres Valhalli, klucz ORS | grupa „tech” tylko dla administratora | zgodne | `tests/test_api.py::test_sim_transeu_url_template_is_admin_only_and_http_only` |
| E5 | Autozapis ustawień | autozapis z szkicem | zgodne | `tests/e2e/test_simulator.py::test_simulator_flow_settings_orders_variants_and_send` |
| F1 | Stan roboczy przeżywa odświeżenie (adres `?w=`, osobny na kartę) | stan na serwerze **per format**, wspólny dla kart i urządzeń konta | świadoma różnica | `tests/e2e/test_simulator.py::test_simulator_workspace_survives_new_tab_and_other_device` |
| F2 | Logowanie kontami, wspólne ciasteczko | to samo ciasteczko w React | zgodne | `tests/e2e/test_accounts_e2e.py::test_setup_admin_login_shared_between_streamlit_and_react` |
| F3 | Obcinanie absurdalnych wartości (waga do 200 t, LDM do 100) | React obcina dane z przeglądarki jako niezaufane, Streamlit nie | świadoma różnica | `tests/test_parity_streamlit_react.py::test_streamlit_and_react_give_the_same_results` |

## Nowe w React (nie ma w Streamlicie)
Jedna baza zleceń ze stałym identyfikatorem (poprawka w tabeli trafia do historii ofert, zapisanych tabel, puli i planów tras; dziennik zmian; poprawione oferty wracają
poprawione przy ponownym wklejeniu - `tests/test_api.py::test_one_order_database_edits_reach_every_copy_of_the_order`), edycja „Zlecenia w wariancie” i całej historii ofert,
trasa powrotna, „Znajdź na Trans.eu”, praca dalej na wariancie z Kalkulatora i powrót (`tests/e2e/test_calc_to_sim.py::test_variant_goes_from_calculator_to_simulator_and_return_trip`),
przeliczanie cen w walutach po bieżącym kursie, eksport CSV tabeli zleceń.

Dodatki z przeglądu użyteczności (też tylko React; logika w `ltl/`, więc ranking jest ten sam):
- **Mapy przybliżają się kółkiem tylko z Ctrl** (bez klawisza strona się przewija, na mapie pojawia się podpowiedź) - `tests/e2e/test_simulator_steps.py::test_map_zooms_only_with_ctrl_and_wheel_otherwise_scrolls_the_page`.
- **Numeracja kroków = numery pinezek na mapie** (S, 1, 2, 3… R; punkt dodatkowy ma swój numer, `variant_detail.step_labels`; ta sama numeracja jest teraz w tabeli Streamlita) - `tests/test_cargo_rules.py::test_reorder_stops_keeps_the_set_of_stops_and_respects_trailer_limits`, `tests/e2e/test_simulator_steps.py::test_step_numbers_match_map_pins_and_order_can_be_changed`.
- **Ręczna kolejność przystanków** w „Przebiegu krok po kroku” (przeciąganie ⠿ albo ▲▼; start pierwszy, powrót ostatni, załadunek przed rozładunkiem, limit naczepy; wariant zostaje w rankingu jako ✏️ i przeżywa „Ponów obliczenia”) i **edycja zleceń w komórkach kroków** - `tests/test_api.py::test_sim_steps_can_be_reordered_by_hand_and_numbering_matches_the_map`, `tests/e2e/test_simulator_steps.py::test_step_table_edits_orders_and_is_shared_with_the_other_tables`.
- **Szybki punkt dodatkowy** przy tabeli zleceń i rankingu (kraj + kod; opcjonalnie data, LDM, waga, kwota i miejsce zrzutu) - `tests/e2e/test_quick_point.py::test_quick_point_next_to_the_orders_table_closes_with_esc_and_shows_up_in_steps`.
- **Status zlecenia z listy rozwijanej** (Fix w realizacji = obowiązkowe w każdym wariancie od razu, bez „Ponów obliczenia”; Sprawdzone = pierwszeństwo przy duplikacie, kolumna w rankingu i podgląd „Tylko sprawdzone”) - `tests/test_api.py::test_order_status_checked_keeps_the_marked_offer_when_the_same_load_is_on_both_exchanges`, `tests/e2e/test_order_status.py::test_status_dropdown_in_the_orders_table_and_in_the_variant_editor`.
- **Kursy walut z NBP co 12 godzin** (ustawienie wspólne „Kursy walut z NBP”, status i „Pobierz teraz”; Streamlit pokazuje je wyszarzone) - `tests/test_nbp.py::test_refresh_saves_rates_once_per_twelve_hours_and_only_when_they_change`, `tests/e2e/test_fx_nbp.py::test_nbp_rates_switch_status_refresh_and_manual_rates`.

## Otwarte
- **B13** (wklejanie bloku z Excela do tabeli zleceń) - jedyna znana funkcja Streamlita bez odpowiednika. Do decyzji, czy jest potrzebna, zanim Streamlit zostanie usunięty.
- Przed usunięciem Streamlita: kilka dni pracy na React z przyciskiem zgłaszania braków; jeśli nic nie wyjdzie, usunąć `calculator.py`, `ltl/ui.py`, `ltl/send_ui.py`, `ltl/mapview.py`,
  `ltl/map_component/`, testy Streamlita, `scripts/start.sh` (jeden proces) i port 8501.
