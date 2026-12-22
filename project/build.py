#!/usr/bin/env python3
"""Сборка внешнего отчета и проверки качества.

Запуск:  pip install -r requirements.txt && python build.py
Если задана переменная BSL_LS_JAR (путь к bsl-language-server-*-exec.jar) и есть java,
дополнительно выполняется анализ BSL Language Server. Ключ --require-bsl-ls делает
этот анализ обязательным (так его запускает ci/external-report.yml).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import tree_sitter_bsl
from tree_sitter import Language, Parser

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "product.json").read_text(encoding="utf-8"))
SOURCE = ROOT / CONFIG["source"]
ORIGINAL = ROOT / CONFIG["original"]
EPF_SOURCE = ROOT / "epf" / "src"


def output_path(source, suffix):
    """Имя файла: <имя из product.json>_v<версия из СведенияОВнешнейОбработке>."""
    code = (source / "ExternalDataProcessor.obj.bsl").read_text(encoding="utf-8")
    version = re.search(r'\.Версия\s*=\s*"([\d.]+)"', code).group(1)
    base = ROOT / CONFIG["output"]
    return base.with_name(f"{base.stem}_v{version}{suffix}")


OUTPUT = output_path(SOURCE, ".erf")
EPF_OUTPUT = output_path(EPF_SOURCE, ".epf")
READ_ONLY = ["ЭтотОбъект", "КомпоновщикНастроек", "СхемаКомпоновкиДанных", "ДополнительныеСвойства"]


def v8unpack(*args):
    subprocess.run([sys.executable, "-m", "v8unpack", *map(str, args)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def files(directory):
    return {p.relative_to(directory).as_posix(): p.read_bytes()
            for p in directory.rglob("*") if p.is_file()}


def fail(message):
    sys.exit(f"ОШИБКА: {message}")


def check_syntax():
    parser = Parser(Language(tree_sitter_bsl.language()))
    for path in [*SOURCE.rglob("*.bsl"), *EPF_SOURCE.rglob("*.bsl")]:
        data = path.read_bytes()
        if data.startswith(b"\xef\xbb\xbf"):
            fail(f"{path.name}: BOM в исходнике")
        # tree-sitter-bsl 0.1.6 ошибочно ругается на "КонецЦикла;" после цикла "Пока":
        # для разбора такие заголовки заменяются на "Для" (номера строк не меняются).
        data = re.sub(r"(?m)^([ \t]*)Пока [^\n]* Цикл[ \t]*$".encode(),
                      r"\1Для Каждого Э Из М Цикл".encode(), data)
        stack = [parser.parse(data).root_node]
        while stack:
            node = stack.pop()
            if node.is_error or node.is_missing:
                fail(f"{path.name}:{node.start_point[0] + 1}: синтаксическая ошибка")
            stack.extend(node.children)
    print("OK  синтаксис BSL (tree-sitter-bsl)")


def check_bsl_ls(required):
    jar = os.environ.get("BSL_LS_JAR")
    if not jar:
        if required:
            fail("не задана переменная BSL_LS_JAR")
        print("--  BSL Language Server НЕ ЗАПУСКАЛСЯ (не задана BSL_LS_JAR)")
        return
    for source in (SOURCE, EPF_SOURCE):
        run_bsl_ls(jar, source)


def run_bsl_ls(jar, source):
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(["java", "-Dfile.encoding=UTF-8", "-Dsun.jnu.encoding=UTF-8", "-jar", jar,
                        "--analyze", "--srcDir", str(source), "--reporter", "json", "--outputDir", out],
                       check=True, env={**os.environ, "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"})
        report = json.loads(next(Path(out).glob("*.json")).read_text(encoding="utf-8"))
    analyzed = report["fileinfos"]
    if len(analyzed) != len(list(source.rglob("*.bsl"))):
        fail("BSL Language Server проанализировал не все модули")
    errors = [(f["path"], d) for f in analyzed for d in f["diagnostics"] if d["severity"] == "Error"]
    for path, diagnostic in errors:
        print(path, diagnostic["range"]["start"]["line"] + 1, diagnostic["code"], diagnostic["message"])
    if errors:
        fail(f"BSL Language Server: ошибок {len(errors)}")
    total = sum(len(f["diagnostics"]) for f in analyzed)
    summary = f"BSL Language Server ({source.parent.name}): ошибок 0, прочих замечаний {total}"
    print(f"OK  {summary}")
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice::{summary}")


def check_read_only_properties():
    if list(SOURCE.glob("*Form*")):
        fail("в отчете появились формы: добавьте проверки модулей форм")
    meta = json.loads((SOURCE / "ExternalDataProcessor.json").read_text(encoding="utf-8"))
    # Табличных частей у этого отчета нет; реквизит только читается.
    names = "|".join(READ_ONLY + ["ЭтоОтчетУНФ"])
    code = (SOURCE / "ExternalDataProcessor.obj.bsl").read_text(encoding="utf-8")
    body = code.split("#Область Инициализация")[0]
    found = re.findall(rf"(?mi)^\s*(?:{names})\s*=|Для\s+(?:Каждого\s+)?(?:{names})\s+(?:Из|=)", body)
    if found:
        fail(f"{meta['name']}: запись в свойства объекта: {found}")
    print("OK  нет записи в read-only свойства объекта")


def build_and_compare():
    OUTPUT.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        v8unpack("-E", ORIGINAL, tmp / "original")
        v8unpack("-B", tmp / "original", tmp / "roundtrip.erf")
        v8unpack("-E", tmp / "roundtrip.erf", tmp / "roundtrip")
        if files(tmp / "original") != files(tmp / "roundtrip"):
            fail("холостой цикл сборки/распаковки дал расхождения")
        print("OK  холостой цикл: 0 расхождений")

        v8unpack("-B", SOURCE, OUTPUT)
        v8unpack("-E", OUTPUT, tmp / "built")
        original, source, built = files(tmp / "original"), files(SOURCE), files(tmp / "built")
        if source != built:
            fail("распаковка собранного .erf не совпадает с исходниками")
        changed = sorted(k for k in original.keys() | built.keys() if original.get(k) != built.get(k))
        if changed != sorted(CONFIG["allowed_differences"]):
            fail(f"неожиданный состав изменений: {changed}")
        print(f"OK  отличия от оригинала только в: {', '.join(changed)}")
    print(f"Собран {OUTPUT.relative_to(ROOT)} ({OUTPUT.stat().st_size} байт)")


def check_epf_form():
    """Без привязки события платформа не вызовет ПриСозданииНаСервере и форма будет пустой."""
    form = next(EPF_SOURCE.glob("Form/*/Form.json")).read_text(encoding="utf-8")
    events = json.loads(form)["form"][0][0][1][19]
    if '"ПриСозданииНаСервере"' not in events:
        fail("epf: обработчик ПриСозданииНаСервере не привязан к форме")
    print("OK  обработчик формы .epf привязан")
    meta = json.loads((EPF_SOURCE / "ExternalDataProcessor.json").read_text(encoding="utf-8"))
    type_id = meta["header"][0][3][1][1][1]
    if [type_id, meta["uuid"], "0"] not in meta["copyinfo"][0][2][1:]:
        fail("epf: тип объекта не зарегистрирован в copyinfo, РеквизитФормыВЗначение не сработает")
    print("OK  тип объекта .epf зарегистрирован")


def build_epf():
    with tempfile.TemporaryDirectory() as tmp:
        v8unpack("-B", EPF_SOURCE, EPF_OUTPUT)
        v8unpack("-E", EPF_OUTPUT, tmp)
        source, built = files(EPF_SOURCE), files(Path(tmp))
        differs = sorted(k for k in source.keys() | built.keys() if source.get(k) != built.get(k))
        if differs:
            fail(f"epf: распаковка не совпадает с исходниками: {differs}")
    print(f"Собран {EPF_OUTPUT.relative_to(ROOT)} ({EPF_OUTPUT.stat().st_size} байт)")


if __name__ == "__main__":
    check_syntax()
    check_bsl_ls("--require-bsl-ls" in sys.argv)
    check_read_only_properties()
    build_and_compare()
    check_epf_form()
    build_epf()
