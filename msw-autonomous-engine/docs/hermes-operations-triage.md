# Hermes MSW — klasyfikacja wyjątków (v1)

## Status
Warstwa wyłącznie odczytowa w istniejącym runtime.catalog. Brak wiadomości, przydziałów, rezerwacji i przelewów. Sam commit lub PR nie oznacza aktywacji na Renderze.

## Źródła
Dane tylko z uwierzytelnionych widoków agregatowych:
- Baza Wykonawców: worker/due/operations_center — totals, health;
- Baza Wykonawców: worker/due/service_health — channels;
- Baza Wykonawców: worker/due/sms_queue — ready, waiting, cases;
- Baza Wykonawców: worker/due/billing_card — ready, requests;
- Rejestr Hermesa: settle/settlements — contractorDueCents, mswDueCents, held, transfers, ownerApprovalRequired.

Nie przekazuj danych klientów, opisów, numerów ani ID spraw. Wartość provenance jest wyłącznie deklaracją; autoryzacja źródeł i nadawcy należy do istniejącej podpisanej kolejki.

## Format wejścia
runtime.catalog przyjmuje opcjonalny ops_snapshot:

    {
      "schema": "msw.hermes.operations.snapshot.v1",
      "provenance": "authenticated_msw_aggregate_connectors",
      "observed_at": "2026-12-14T20:20:00+00:00",
      "sources": {
        "operations": {"totals": {"withoutAvailable": 5, "urgent": 0, "overdue": 0}, "health": {"uncertain": 1}},
        "service_health": {"channels": [{"channel": "email", "uncertain": 1, "stuck": 0}]},
        "sms": {"ready": false, "waiting": 0, "cases": true},
        "billing": {"ready": false, "requests": 0},
        "settlements": {"contractorDueCents": 0, "mswDueCents": 0, "held": 0, "transfers": false, "ownerApprovalRequired": true}
      }
    }

To ilustracyjne wartości agregatów, nie podpisane dane produkcyjne. Wiek snapshotu do 30 minut.

## Format wyjścia i zasady
runtime.catalog.hermes_operations zwraca:
- hermes_work: rutynowe braki dopasowania i niesprawną bramkę SMS — do obsługi przez istniejące kolejki;
- holds: niepewne statusy wysyłek; sprawdź stan u dostawcy, nigdy nie ponawiaj bez potwierdzenia;
- owner_attention: pilne sprawy, ważne decyzje finansowe, spory i decyzje blokujące;
- financial_transfers_executed=false, messages_sent=false, assignments_created=false — brak efektów ubocznych.

Wysłana oferta nie jest przydzieloną pracą. Odbiór nie oznacza wpłaty. Należność nie oznacza wykonanej wypłaty. Warunki, potwierdzenia, obliczenia i rozrachunki zachowuje jedyny źródłowy CRM.

## Test i bezpieczne wdrożenie
1. Uruchom: python -m unittest tests.test_hermes_operations_triage tests.test_hermes_operations_catalog -v
2. CI i review zmian; najpierw sprawdź runtime.catalog bez ops_snapshot, aby zachować kompatybilność.
3. Dołącz wewnętrzny, uwierzytelniony adapter odczytów źródłowych; nie pobieraj danych od anonimowych klientów.
4. Testuj z prawdziwymi zagregowanymi snapshotami; odczytaj SHA/ACK i upewnij się, że nie zmieniły się konta, stan płatności, przydziały i wysyłki.
5. Pamiętaj, że worker na Renderze ma niestandardowy rozkaz startowy związany z aktywacją wtyczek. Nie restartuj ani nie nadpisuj go bez kopii, review i rollback.
6. Dopiero po pozytywnych testach produkcyjnych dodaj konsumpcję tej klasyfikacji do już istniejącego godzinnego koordynatora; nie twórz drugiego automatu.

Nie obiecuj właścicielowi skutku dopóki rzeczywista akcja nie ma potwierdzenia źródłowego.