# MSW Voice — izolowana wtyczka Hermes Agent

Integracja z `msw-faster-whisper-pilot` na bezpłatnym Renderze.
Działa przez natywny PluginManager Hermesa: `plugin.yaml` i `register(ctx)`.
NIE jest dostawcą LLM ani pełnym systemem produkcyjnej obsługi głosu.

## Bezpieczny tryb początkowy

- Narzędzie `msw_voice_health` sprawdza gotowość usługi i wykonany test syntetyczny.
- `msw_voice_transcribe_synthetic` przyjmuje wyłącznie nazwy `synthetic-*.wav` z wydzielonego katalogu `/var/data/msw-hermes/voice-test` (lub `MSW_VOICE_TEST_DIR`).
- Zapisz klucz `MSW_VOICE_TOKEN` tylko w sekrecie środowiska Hermesa, nigdy w pliku wtyczki. To TEN SAM klucz ustawiony po stronie usługi Whisper. Bez klucza transkrypcja jest zablokowana.
- Plik: WAV, PCM16 mono, 16 kHz, maksymalnie 12 sekund i 400 KB. Żadnych nagrań klientów w pilotażu.
- Żadnego automatycznego ponowienia błędnego żądania, brak zmian w głównym routerze modeli i brak wysyłek do klientów.

## Instalacja (gdy dostęp do powłoki Hermesa jest dostępny)

Skopiuj katalog `msw-voice` do `~/.hermes/plugins/msw-voice`.
Wykonaj `hermes plugins enable msw-voice`, przetestuj `msw_voice_health`.
Konfigurację sekretu wykonaj poprzez istniejący menedżer sekretów operatora (bez wklejania kluczy do czatu/GitHub).
Dodawanie do produkcyjnej trasy tylko po testach jakości, kosztów i czasu odpowiedzi.

## Dowód

2026-12-14 00:56:51 UTC — log Render `msw_whisper_inference_test synthetic=true passed=true`; wdrożenie `dep-dcfjt98m7kps73ekdub0`, usługa `srv-dcfjsbk0916s73ba0vlg`.
