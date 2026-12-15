"""Offline synthetic qualification harness for existing MSW local models.
No network calls, real customer data, model training, credentials or activation.
"""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path

MODELS = ('local-qwen3-0.6b', 'msw-owned-llm')
SYMPTOMS = {
    'electrical': ['nie działa gniazdko elektryczne', 'wybija bezpiecznik', 'brak zasilania w obwodzie', 'migają lampy', 'uszkodzony włącznik światła', 'nie działa rozdzielnica', 'awaria instalacji elektrycznej', 'nie działa obwód oświetlenia', 'przepalony bezpiecznik', 'uszkodzony przewód zasilający'],
    'lock': ['klucz nie obraca się w zamku', 'uszkodzona wkładka drzwi', 'zatrzaśnięte drzwi wejściowe', 'zamek nie rygluje drzwi', 'pęknięty klucz w zamku', 'wymiana zamka drzwi', 'zacina się mechanizm zamka', 'zgubiono klucz do mieszkania', 'zamek szyfrowy drzwi nie otwiera', 'awaria elektrozaczepu drzwi'],
    'welding': ['pęknięty stalowy wspornik', 'potrzebne spawanie uchwytu', 'pęknięty spaw ramy', 'oderwane metalowe mocowanie', 'spawanie stalowej konstrukcji', 'naprawa spawu balustrady', 'łączenie stalowych profili', 'uszkodzona spawana rama', 'spawanie aluminium', 'pęknięte metalowe złącze wymagające spawania'],
    'gate': ['brama przesuwna nie otwiera się', 'nie działa napęd bramy', 'brama wjazdowa zacina się', 'szlaban nie podnosi się', 'pilot bramy nie reaguje', 'brama garażowa nie domyka się', 'awaria fotokomórki bramy', 'brama skrzydłowa zatrzymuje się', 'uszkodzona prowadnica bramy', 'napęd bramy garażowej hałasuje'],
    'plumbing': ['wyciek spod zlewu', 'cieknie kran', 'pękła rura wodna', 'zapchany odpływ', 'nieszczelny zawór wodny', 'brak ciśnienia wody', 'przecieka syfon', 'cieknie spłuczka', 'uszkodzony wężyk wodny', 'wyciek z przyłącza wody'],
    'spa': ['jacuzzi nie grzeje wody', 'awaria pompy jacuzzi', 'nie działa panel sterowania spa', 'sauna nie osiąga temperatury', 'jacuzzi zgłasza błąd przepływu', 'uszkodzona dysza jacuzzi', 'piec sauny nie działa', 'awaria filtra wanny spa', 'jacuzzi nie włącza masażu', 'serwis sterownika sauny'],
    'other': ['nie działa odkurzacz centralny', 'potrzebny montaż półki', 'uszkodzony projektor', 'awaria traktorka ogrodowego', 'mechanizm rolety nie działa', 'uszkodzone koło fotela', 'naprawa rynny', 'potrzebne czyszczenie klimatyzacji', 'awaria drukarki', 'nie działa kosiarka'],
}
PREFIX = ('Zgłoszenie:', 'Proszę o serwis:', 'Objaw usterki:', 'Do sprawdzenia:', 'Potrzebna wizyta:')
SUFFIX = ('W domu.', 'W lokalu usługowym.', 'Na terenie obiektu.')

def cases():
    # Balanced, deterministic, unique. Paraphrases share symptom families;
    # not an independent natural-language holdout or proof of generalization.
    families = [(label, i, symptoms[i]) for i in range(10) for label, symptoms in SYMPTOMS.items()]
    result = []
    for suffix in SUFFIX:
        for prefix in PREFIX:
            for label, i, symptom in families:
                if len(result) == 1000:
                    return result
                result.append({'id': f'msw-synthetic-{len(result)+1:04d}',
                    'task': 'lead_triage', 'description': f'{prefix} {symptom}. {suffix}',
                    'expected': label, 'family': f'{label}-{i}', 'synthetic': True})
    return result


def evaluate(results, model):
    if model not in MODELS:
        raise ValueError('unsupported_model')
    gold = {c['id']: c for c in cases()}
    seen, correct, valid, times = set(), 0, 0, []
    metrics = {k: {'total': 0, 'valid': 0, 'correct': 0} for k in SYMPTOMS}
    for c in gold.values(): metrics[c['expected']]['total'] += 1
    for r in results:
        if r.get('model') != model or r.get('id') not in gold or r['id'] in seen:
            raise ValueError('wrong_model_unknown_or_duplicate_case')
        seen.add(r['id'])
        expected = gold[r['id']]['expected']; m = metrics[expected]
        # Never count status-only, simulated, paid or unknown outcomes.
        proof = r.get('receipt_sha256', '')
        if (r.get('outcome') != 'verified_inference' or r.get('paid_api_calls') != 0
            or r.get('live') is not True or not isinstance(proof, str) or len(proof) != 64
            or any(c not in '0123456789abcdef' for c in proof)
            or r.get('observed') not in SYMPTOMS):
            continue
        latency = r.get('latency_ms')
        if type(latency) not in (int, float) or not math.isfinite(latency) or latency < 0:
            continue
        times.append(latency); valid += 1; m['valid'] += 1
        if r['observed'] == expected: correct += 1; m['correct'] += 1
    return {'model': model, 'expected': len(gold), 'submitted': len(seen), 'valid': valid,
        'correct': correct, 'coverage': valid/len(gold), 'accuracy_all_cases': correct/len(gold),
        'accuracy_valid': correct/valid if valid else None, 'by_category': metrics,
        'p95_latency_ms': sorted(times)[math.ceil(.95*len(times))-1] if times else None,
        'receipt_scope': 'format_only; independent receipt authenticity and provenance required',
        'production_activation': False, 'generalization_verified': False}


def self_test():
    rows = cases()
    assert len(rows) == len({r['id'] for r in rows}) == len({r['description'] for r in rows}) == 1000
    assert all(len(r['description'].encode()) <= 500 for r in rows)
    assert len({r['family'] for r in rows}) == 70
    assert max(collections.Counter(r['expected'] for r in rows).values()) - min(collections.Counter(r['expected'] for r in rows).values()) <= 1
    assert evaluate([], MODELS[0])['valid'] == 0
    a = {'id': rows[0]['id'], 'model': MODELS[0], 'observed': rows[0]['expected'],
         'live': True, 'outcome': 'verified_inference', 'paid_api_calls': 0,
         'receipt_sha256': 'a'*64, 'latency_ms': 10}
    assert evaluate([a], MODELS[0])['correct'] == 1  # synthetic unit test, not model evidence
    assert evaluate([{**a, 'live': False}], MODELS[0])['valid'] == 0
    assert evaluate([{**a, 'paid_api_calls': 1}], MODELS[0])['valid'] == 0
    assert evaluate([{**a, 'outcome': 'unknown'}], MODELS[0])['valid'] == 0
    assert evaluate([{**a, 'receipt_sha256': ''}], MODELS[0])['valid'] == 0
    try: evaluate([a, a], MODELS[0])
    except ValueError: pass
    else: raise AssertionError('duplicate accepted')
    print('11 offline assertions PASS; 0 model calls; no production changes')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--generate', type=Path)
    p.add_argument('--evaluate', type=Path)
    p.add_argument('--model', choices=MODELS)
    p.add_argument('--self-test', action='store_true')
    args = p.parse_args()
    if args.self_test: self_test()
    if args.generate:
        raw = ''.join(json.dumps(c, ensure_ascii=False)+'\n' for c in cases()).encode()
        args.generate.write_bytes(raw)
        print(json.dumps({'cases': 1000, 'sha256': hashlib.sha256(raw).hexdigest(), 'synthetic': True}))
    if args.evaluate:
        if not args.model: p.error('--evaluate requires --model')
        rows = [json.loads(l) for l in args.evaluate.read_text(encoding='utf-8').splitlines() if l.strip()]
        print(json.dumps(evaluate(rows, args.model), indent=2))

if __name__ == '__main__': main()
