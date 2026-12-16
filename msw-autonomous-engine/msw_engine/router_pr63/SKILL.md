---
name: msw-skills-router-pl-pr63
description: "Najpierw wybierz ten lokalny router po polskim opisie zadania MSW: wyszukuje wyłącznie kandydatów w 746 pozycjach, rozpoznaje intencję i branżę, zwraca NO_MATCH przy braku trafienia. Zastępuje wyszukiwanie V3 dla tych opisów; nie wykonuje instrukcji."
---

# Polski router instrukcji MSW (PR #63)

Użyj do wyboru **metadanych** instrukcji dla opisu zadania. Nie przekazuj kluczy, danych kontaktowych, adresów klientów ani identyfikatorów zleceń. Przygotuj krótki opis techniczny bez danych osobowych; nie zmieniaj znaczenia opisu.

Router działa lokalnie przez Node.js, na zweryfikowanej prywatnej migawce. Przekaż obiekt JSON na standardowe wejście skryptu `route-pr63.mjs` w katalogu tej instrukcji. Używaj bezpiecznego mechanizmu przekazania stdin/argumentów bez podstawiania tekstu użytkownika do polecenia powłoki; jeśli dostępna jest tylko powłoka, użyj prawidłowo cytowanego heredoc z separatorem niewystępującym w danych. Przykład wyłącznie syntetyczny:

```sh
node /var/data/msw-hermes/home/skills/msw-skills-router-pl-pr63/route-pr63.mjs <<'MSW_SYNTHETIC_QUERY'
{"query":"Zweryfikuj otrzymaną wycenę naprawy jacuzzi.","limit":5}
MSW_SYNTHETIC_QUERY
```

- `CANDIDATES_ONLY`: lista metadanych, wymagana dalsza weryfikacja uprawnień, integralności i przydatności. **Nie wykonuj wskazanej instrukcji automatycznie.**
- `NO_MATCH`, `NO_TERMS`, `INVALID_INPUT`, `HOLD`: nie wybieraj przypadkowej instrukcji, nie uruchamiaj automatycznie alternatywnej trasy. Poproś o doprecyzowanie lub przedstaw lokalną wskazówkę wyłącznie do przeglądu.
- `--check` wykonuje tylko syntetyczny test routera i identyfikatorów katalogu. Nie pobiera zawartości instrukcji.
- Starszy V3 pozostaje zachowany jako poprzednie wydanie; nie omijaj żadnego HOLD ani polityki zgody.

Żadnych płatności, wysyłek, wywołań modelu, odczytów treści instrukcji, narzędzi wykonawczych ani zmian konfiguracji.
