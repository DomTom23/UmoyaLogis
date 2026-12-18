# Czas pracy kierowcy w kalkulacjach - zasady i audyt

Źródło zasad: <https://kierowca.asmo-solutions.pl/czas-pracy-kierowcy/> (rozporządzenie (WE) 561/2006, ustawa o czasie pracy kierowców, rozporządzenie 165/2014;
stan opisany tam na rok 2026/2027). Implementacja: `ltl/worktime.py` (`WorkRules`), `costs.trip_time` (koszty), `schedule._simulate_rules` (harmonogram),
ustawienia `s_wk_*` + `s_drest` + `s_wrest` (grupa „Czas i terminy”), testy `tests/test_worktime.py`.

## 1. Co mówią przepisy (liczby ze strony)

| Zakres | Limit | Uwagi |
|---|---|---|
| Dzienny czas **jazdy** | 9 h | 10 h najwyżej 2 razy w tygodniu; północ nie zeruje doby jazdy |
| Jazda bez przerwy | 4,5 h | potem 45 min przerwy (albo 15 + 30 min, w tej kolejności); po drugim odcinku 4,5 h zaczyna się odpoczynek, więc dodatkowa przerwa niepotrzebna |
| Załadunek / rozładunek | nie jest jazdą | „czas jazdy się zatrzymuje, czas pracy biegnie dalej”; **nie zeruje** licznika 4,5 h |
| Tygodniowy czas jazdy | 56 h | tydzień = poniedziałek 00:00 - niedziela 24:00 |
| Dwutygodniowy czas jazdy | 90 h | każde dwa kolejne tygodnie (56 + 34 + 56 + 34...) |
| Odpoczynek dzienny | 11 h | musi zmieścić się w 24 h od końca poprzedniego (doba pracy z przerwami = 13 h); skrócony 9 h najwyżej 3 razy między odpoczynkami tygodniowymi (doba do 15 h); dzielony 3 + 9 h |
| Odpoczynek tygodniowy | 45 h | skrócony do 24 h z rekompensatą; najpóźniej po 6 x 24 h (144 h) od poprzedniego; regularny poza kabiną |
| Czas pracy (jazda + załadunek, rozładunek, dokumenty, oczekiwanie) | 8 h na dobę (norma), do 12 h w systemie równoważnym | 60 h w jednym tygodniu, średnio 48 h w okresie rozliczeniowym do 4 miesięcy |
| Praca w porze nocnej (Polska) | 10 h między odpoczynkami | |
| Załoga dwuosobowa | odpoczynek 9 h w ciągu 30 h | limity jazdy każdego kierowcy bez zmian |

## 2. Co nie zgadzało się w programie (przed zmianą)

| # | Było | Zgodnie z przepisami | Skutek |
|---|---|---|---|
| 1 | „Dzień pracy” = **9 h jazdy i obsługi razem** (`ceil((jazda + 2 h na przystanek) / 9)`) | limit 9 h dotyczy wyłącznie jazdy; obsługa liczy się do czasu pracy (do 12 h) i doby (13 h) | zawyżone dni i koszty: 430 km = 2 dni (600 EUR pracy), a to jedna doba (11,4 h); szacunki cen przechodziły limit 2 x koszt |
| 2 | brak przerwy 45 min po 4,5 h jazdy | obowiązkowa | harmonogram za krótki o 45-90 min na dobę jazdy; okna czasowe oceniane zbyt optymistycznie |
| 3 | brak wydłużenia jazdy do 10 h | 2 razy w tygodniu | trasy 9-10 h jazdy liczone jako dwie doby |
| 4 | **czekanie na okno nie liczyło się do doby**; odpoczynek dobowy zawsze 11 h bez reguły 24 h | doba (czekanie + praca + przerwy) najwyżej 13 h | harmonogram dopuszczał doby dłuższe niż legalne (np. 8 h czekania + 9 h jazdy) |
| 5 | skrócony odpoczynek 9 h tylko jako ręczna zmiana `s_drest` (bez limitu 3 razy) | max 3 razy między odpoczynkami tygodniowymi | brak kontroli |
| 6 | odpoczynek tygodniowy dopiero po 56 h jazdy | także po 90 h w dwóch tygodniach, po 60 h pracy i **najpóźniej po 144 h** od poprzedniego | trasy z krótkimi dobami (czekanie, mała jazda) bez odpoczynku tygodniowego |
| 7 | brak limitu 90 h / 2 tygodnie | obowiązuje | trasy > 56 h jazdy bez wzoru 56 + 34 |
| 8 | brak limitu czasu pracy w dobie i tygodniu | 8/12 h w dobie, 60 h w tygodniu | praca „za darmo” ponad normę |

## 3. Co jest teraz (domyślnie włączone: `s_wk_on`)

* **Jazda**: 9 h na dobę, 10 h w `s_wk_ext` dobach tygodnia (domyślnie 2), 56 h w tygodniu, 90 h w dwóch tygodniach (56 + 34 + 56...). Obsługa nie liczy się do jazdy.
* **Przerwa**: 45 min po każdych 4,5 h jazdy (licznik jazdy nie zeruje się na załadunku); czekanie na okno dłuższe niż 45 min jest przerwą.
* **Doba**: jazda + obsługa + przerwy + czekanie najwyżej `24 h - odpoczynek dobowy` = 13 h (15 h, gdy `s_wk_short` > 0 i wolno skrócić odpoczynek do 9 h);
  czas pracy w dobie (jazda + obsługa) najwyżej `s_wk_work` = 12 h (norma 8 h, system równoważny 12 h).
* **Tydzień**: odpoczynek tygodniowy (`s_wrest`, 45 h) po 56 h jazdy, po 90 h w dwóch tygodniach, po 60 h pracy albo najpóźniej po 144 h; czekanie 45 h i więcej też go zalicza.
* **Koszty**: `trip_time` liczy doby pracy (`worktime.duty_days`) i odpoczynki tygodniowe (`weeks_needed`, każdy dodaje `weekly_rest_days` doby do kosztu); harmonogram i koszty
  mają ten sam model, a test sprawdza, że harmonogram nigdy nie zajmuje więcej dób, niż koszty płacą.
* **Szybkość**: realistyczne zasady dopuszczają więcej wariantów i kosztują więcej na sprawdzenie okien, więc wyszukiwanie z oknami czasowymi jest ok. 2,5 razy wolniejsze (400 ofert: 1,7 -> 4,5 s).
* **Wyłączenie**: `s_wk_on` = nie przywraca dawny, uproszczony model (testy `ref_*` i część tabel referencyjnych dalej z niego korzysta).

## 4. Czego świadomie nie odwzorowujemy

* podział odpoczynku dobowego 3 + 9 h i przerwy 15 + 30 min (suma ta sama, więc koszty i terminy zawyżone bezpiecznie);
* skrócony odpoczynek tygodniowy (24 h) z rekompensatą i dwa kolejne skrócone poza krajem (wyjątek międzynarodowy);
* pracę w porze nocnej (limit 10 h zależy od zakładowej definicji nocy);
* średnią 48 h tygodniowo w okresie rozliczeniowym i normę 8 h na dobę z nadgodzinami (koszt dnia to ryczałt `s_day`);
* załogę dwuosobową, wyjątki (prom, art. 12 - nadzwyczajne okoliczności) i zakazy ruchu ciężarówek;
* tydzień kalendarzowy poniedziałek - niedziela: tydzień liczymy od ostatniego odpoczynku tygodniowego (start trasy = świeży kierowca, bez przeniesienia
  godzin z poprzedniej trasy; to kolejny krok, gdyby trzeba było pilnować łańcucha tras auta).
