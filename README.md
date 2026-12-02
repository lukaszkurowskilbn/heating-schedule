# Harmonogram ogrzewania (Home Assistant)

Kalendarz nastaw głowic termostatycznych sterowany termometrami pokojowymi,
kalendarzem zmian (Google) i planem lekcji (Vultron). Panel „Ogrzewanie" w menu bocznym.

## Instalacja

1. HACS → menu ⋮ → Repozytoria niestandardowe → adres repo, typ *Integracja* → pobierz.
   Albo ręcznie: skopiuj `custom_components/heating_schedule` do `/config/custom_components/`.
2. Restart Home Assistant.
3. Ustawienia → Urządzenia i usługi → Dodaj integrację → **Harmonogram ogrzewania**.
4. Integracja startuje w **trybie testowym**: liczy i loguje decyzje, ale nie wysyła komend.
   Po sprawdzeniu kliknij żółtą plakietkę w nagłówku panelu, żeby zaczęła sterować.

## Jak działa

- Każdy blok ma zakres **od–do °C**. Poniżej „od" głowica dostaje `heat` + nastawę 35°C,
  po dojściu do „do" dostaje `off`. Sterowanie idzie po termometrze pokojowym, nie po czujniku głowicy.
- Poza blokami głowica jest wyłączona (`off`).
- Komenda jest weryfikowana po 60 s, ponawiana 3 razy, potem powiadomienie i próba co 10 min.
- Brak działającego termometru: głowica reguluje sama na zaokrąglonej nastawie bloku + powiadomienie.
- Klimatyzator (opcjonalnie): na starcie bloku, gdy brakuje ≥ 2°C; wyłącza się na dolnej granicy
  zakresu albo po 60 min. Klimatyzator, który już pracuje, nie jest przejmowany.

### Reguły (priorytet malejąco)

| Reguła | Opis |
|---|---|
| Ręczne | Zmiana na głowicy / w aplikacji albo przycisk w panelu. Trzyma do najbliższej granicy bloku, maks. 4 h. |
| Dogrzewanie przed zmianą | „Praca dzień" / „Praca krótki": 03:00–06:30 do 21°C w wybranych strefach. |
| Chłopcy | Poza lekcjami (Vultron, bez odwołanych, +30 min dojazdu): 06–23 21–21.5°C, noc 19°C. W czasie lekcji off. |
| Magda w domu | Dni robocze 09–22 w salonie, gdy Magda nie jest w pracy ani w drodze. |
| Harmonogram | Bloki tygodniowe edytowane w kalendarzu. |
| Światło | Po końcu bloku grzanie trwa, dopóki pali się wskazane światło (najdalej do 02:00). |

## Panel

- **Kalendarz**: 7 dni × strefy. Klik w pełny blok = edycja, klik w puste miejsce = nowy blok.
  Bloki w paski wynikają z reguł.
- **Urządzenia**: podmiana głowic, termometrów (z kolejnością zapasowych), klimatyzatora, świateł.
- **Reguły**: kalendarz, słowa kluczowe i godziny zmian, plan lekcji, parametry regulatora.

## Testy

```
pip install -r requirements_test.txt
pytest
```
