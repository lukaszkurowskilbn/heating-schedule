# Harmonogram ogrzewania: projekt (zatwierdzony 2026-12-02)

## Cel
Sterowanie głowicami termostatycznymi (Tuya, chmura, krok 1°C, własny czujnik niewiarygodny)
według termometrów pokojowych, kalendarza zmian Magdy (`calendar.familijne_2`) i planu lekcji
z Vultron, z panelem-kalendarzem do edycji.

## Decyzje użytkownika
- „Wyłącz" = `hvac_mode: off`.
- Praca dzień 06:00–18:00, krótki 06:00–14:30, noc 18:00–06:00, dojazd 30–40 min (przyjęto 40).
- Zielony: do 23:00 21–21.5°C, potem 19°C.
- Panel jako własna integracja z własnym panelem.
- Klimatyzatory: tylko szybkie dogrzewanie na starcie bloku (także 03:00), próg 2°C.
- Encje (głowice, termometry, klimatyzatory, światła, kalendarz, sensory planu) podmieniane w panelu.

## Architektura
- `core/` (czysty Python, pytest): `model` (konfiguracja + walidacja), `shifts` (kalendarz → zmiany),
  `school` (plan → nieobecność), `intervals`, `resolver` (reguły → odcinki), `controller` (histereza, AC).
- `engine.py`: pętla co 60 s + reakcja na zmiany encji; komendy, weryfikacja, wykrywanie ręcznych zmian.
- `websocket_api.py`: `get`, `set_config`, `override`.
- `frontend/heating-schedule-panel.js`: panel bez builda.
- `sensor.py`: stan strefy (historia).
- Konfiguracja w `.storage/heating_schedule.config`, stan ręczny/AC w `.storage/heating_schedule.runtime`.

## Strefy domyślne
| Strefa | Głowice | Termometr | Klimatyzator |
|---|---|---|---|
| sypialnia | climate.niebieski | sensor.termometr_niebieski_temperatura | climate.aux_cloud_1cd1d72b3929_ac |
| salon_kuchnia | climate.salon, climate.kuchnia | sensor.salon_temperatura (zapas: kuchnia) | climate.lukasz_salon |
| lazienka | climate.lazienka | sensor.lazienka_temperatura | brak |
| zielony | climate.chlopcy_grzejniki | sensor.salon_express_temperatura (termometr „salon express” wisi u chłopców, potwierdzone 2026-12-02) | climate.aux_cloud_1cd1d72b6079_ac |

## Bloki domyślne
- sypialnia: pn–pt 07–17 21.7–22.2; codziennie 20–23 21–22.
- salon_kuchnia: pn–pt 16–22 21.7–22.2; sob–ndz 09–24 21.7–22.2; światła `switch.salon_switch_1/2`, `switch.lampka_switch_1` do 02:00.
- lazienka: codziennie 17–23 21.7–22.2.
- zielony: brak bloków, reguła „Chłopcy".

## Bezpieczeństwo
- Start w trybie testowym (bez komend).
- Min. 5 min między przełączeniami histerezy.
- Stan dogrzewania AC jest zapisywany, więc restart HA nie zostawi włączonego klimatyzatora bez nadzoru.
- Wyłączenie strefy w panelu = integracja jej nie dotyka.

## Znane ograniczenia
- Status `PRZEN` w planie lekcji jest traktowany jak zwykła lekcja (znaczenie niepotwierdzone).
- Vultron udostępnia bieżący i następny tydzień; dalsze dni liczone jako „w domu".
- Zmiana czasu (DST) nie jest obsłużona specjalnie.
