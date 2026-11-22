"""소스마다 그래프를 정답과 맞춰 빠짐, 값 틀림, 여분, 중복을 센다"""
from kg_common.runtime import connect, write_run


def compare(expected, actual):
    got, duplicated = {}, []
    for key, value in actual:
        if key in got:
            duplicated.append(key)
        got[key] = value

    missing = sorted((k for k in expected if k not in got), key=str)
    extra = sorted((k for k in got if k not in expected), key=str)
    wrong = sorted(((k, expected[k], got[k]) for k in expected if k in got and got[k] != expected[k]), key=str)
    return {
        "expected": len(expected),
        "extracted": len(actual),
        "correct": len(expected) - len(missing) - len(wrong),
        "recall": round((len(expected) - len(missing)) / len(expected), 3) if expected else 0.0,
        "precision": round((len(got) - len(extra)) / len(got), 3) if got else 0.0,
        "missing": missing, "wrong": wrong, "extra": extra, "duplicated": duplicated,
    }


def diff(want, have):
    if isinstance(want, dict):
        return ", ".join(f"{f} 정답 {want[f]}, 그래프 {have[f]}" for f in want if want[f] != have[f])
    return f"정답 {want}, 그래프 {have}"


def show(title, result, describe):
    print(f"{title}  정답 {result['expected']}, 뽑음 {result['extracted']}, 맞음 {result['correct']}  "
          f"재현율 {result['recall']}  정밀도 {result['precision']}")
    for k in result["missing"]:
        print(f"  빠짐    {describe(k)}")
    for k, want, have in result["wrong"]:
        print(f"  값 틀림 {describe(k)}  {diff(want, have)}")
    for k in result["extra"]:
        print(f"  여분    {describe(k)}")
    for k in result["duplicated"]:
        print(f"  중복    {describe(k)}")


def run(driver, sources):
    report = {}
    for source in sources:
        expected, actual = source.expected(), source.actual(driver)
        groups = {source.group(k) for k in expected} | {source.group(k) for k, _ in actual}
        for group in sorted(groups, key=str):
            title = source.name if group is None else f"{source.name} {group}"
            result = compare({k: v for k, v in expected.items() if source.group(k) == group},
                             [(k, v) for k, v in actual if source.group(k) == group])
            report[title] = result
            show(title, result, source.describe)
    return report


def main(sources, runs_dir):
    with connect() as driver:
        report = run(driver, sources)
    print(f"기록 {write_run(runs_dir, 'grade', report).name}")
