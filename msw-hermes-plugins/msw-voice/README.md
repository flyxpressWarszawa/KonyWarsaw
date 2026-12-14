# MSW Voice 0.2 — narzędzia Hermesa

Wtyczka korzysta z osobnego, działającego serwera [MSW Whisper](https://msw-faster-whisper-pilot.onrender.com) (Render free, lokalny model faster-whisper Tiny).

## Udostępnione Hermesowi narzędzia

- `msw_voice_health` — monitorowanie dostępności.
- `msw_voice_transcribe_synthetic` — syntetyczne WAV, izolowany katalog `/var/data/msw-hermes/voice-test`.
- `msw_voice_issue_upload_link` — wygeneruj **jednorazowy** prywatny link do formularza nagrania (10 minut), z obowiązkowym potwierdzeniem zgody przez nagrywającego. To **nie wysyła wiadomości do klienta**.
- `msw_voice_fetch_result` — odbierz transkrypcję po identyfikatorze z formularza. Wynik usuwany z pamięci serwera po odczycie. Brak trwałego archiwum.

## Granice dostępności

Model Tiny działa lokalnie na CPU Render, ale bez gwarantowanego SLA; bezpłatny plan zasypia. Maksymalnie 12 sekund nagrania, 400 KB. Serwer odrzuca zły format, brak podpisanego linku, powtórny upload, brak zgody, nieautoryzowany odbiór i nieprawidłowe identyfikatory.

Treści klientów są przesyłane do serwera Render pod osobnym adresem HTTPS, **nie do zewnętrznego API modelu**. Dźwięk jest przetwarzany wyłącznie w pamięci, bez zapisu pliku; rozpoznany tekst może czekać w pamięci serwera do 10 minut lub do jednokrotnego odbioru.

Nie udostępniaj jednorazowego linku publicznie, nie zapisuj go w repozytorium i nie rozsyłaj do listy mailingowej. **Nie uruchamiaj automatycznie komunikacji wychodzącej**, połączeń, płatności, zmian danych klientów ani akcji technicznych na podstawie samego transkryptu. Klient musi potwierdzić jego poprawność.

Sekret `MSW_VOICE_TOKEN` znajduje się wyłącznie w ustawieniach środowiska Render po obu stronach. Nie wstawiaj go do plików, ticketów ani odpowiedzi.

## Procedura wykorzystania

1. Hermes odbiera od klienta prośbę o wiadomość głosową i generuje `msw_voice_issue_upload_link`.
2. Hermes zwraca jednorazowy URL temu klientowi, bez automatycznych wiadomości.
3. Klient otwiera formularz, wybiera krótkie nagranie i potwierdza zgodę; widzi identyfikator zgłoszenia.
4. Po podaniu tego identyfikatora Hermes wywołuje `msw_voice_fetch_result`.
5. Hermes przedstawia transkrypcję klientowi do zatwierdzenia, nie wykonuje na jej podstawie samodzielnych zleceń.

## Testy

Wersja 0.1.1 miała potwierdzone 2/2 narzędzia, skaner safe oraz inferencję syntetycznego WAV. Wersja 0.2.0 wymaga odrębnego dowodu 4/4 narzędzi i testu przebiegu odbioru. Nie oznaczać jako zweryfikowane przed wynikami z logów.
