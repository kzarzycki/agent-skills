"""smart_read.py lists a file's symbols and prints one of them with exact line numbers (#4942)."""

import importlib.util
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "guards" / "scripts" / "smart_read.py"
spec = importlib.util.spec_from_file_location("smart_read_test", SCRIPT)
assert spec and spec.loader
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)


def marked(source: str) -> tuple[str, dict[str, tuple[int, int]]]:
    """`source`, and each `name` with its expected range, read from `<<name` and `>>name` marks
    at a line's end."""
    lines, ranges = [], {}
    for number, line in enumerate(source.split("\n"), 1):
        while " <<" in line or " >>" in line:
            cut = max(line.rfind(" <<"), line.rfind(" >>"))
            line, mark = line[:cut], line[cut + 1 :]
            start, end = ranges.get(mark[2:], (0, 0))
            ranges[mark[2:]] = (number, end) if mark[:2] == "<<" else (start, number)
        lines.append(line)
    return "\n".join(lines), ranges


PYTHON = """\
import os


@decorator <<Store
class Store:
    @property <<Store.save
    def save(self):
        text = "def not_me(): }"
        return text >>Store.save >>Store


async def fetch(): <<fetch
    def inner(): <<fetch.inner
        pass >>fetch.inner
    return inner >>fetch
"""

SWIFT = """\
import Foundation

public actor Pipeline { <<Pipeline
    // func ghost() { <<
    /* outer /* nested { */ still { */
    let brace = "}" + #"raw "quoted" }"#
    init?(name: String) { <<Pipeline.init
        self.name = name
    } >>Pipeline.init

    @MainActor <<Pipeline.saveProcessingResult
    func saveProcessingResult(
        _ result: Result,
        then: () -> Void = {}
    ) async throws {
        let text = "a \\(dict["}"]) b {"
        let block = \"\"\"
        }
        \"\"\"
    } >>Pipeline.saveProcessingResult
} >>Pipeline

protocol Named { <<Named
    func first() -> String <<Named.first >>Named.first
    func second() <<Named.second >>Named.second
} >>Named

extension Array { <<Array
    class func make() -> Pipeline { <<Array.make
        Pipeline()
    } >>Array.make
} >>Array
"""

TYPESCRIPT = """\
export class Store { <<Store
  private re = /[{}]+\\//g;
  async load<T>(id: string): Promise<{ a: T }> { <<Store.load
    const s = `x ${id ? "}" : `{`} y`;
    if (id) { return fetch(id, () => { }); }
  } >>Store.load
} >>Store

export interface Shape { <<Shape
  area(): number; <<Shape.area >>Shape.area
} >>Shape

export function parse({ a }: { a: string }): { b: number } { <<parse
  // }
  return { b: 1 }
} >>parse

export const render = async (props: Props) => { <<render
  return <p>Don't stop {props.name}</p>
} >>render

const twice = (x: number) => x * 2; <<twice >>twice

export type Pair = { <<Pair
  a: string
} >>Pair

describe("x", () => {
  it("y", () => {})
})

export function quote(ok: boolean) { <<quote
  const open = /[{]+\\//g
  const close = s.split(/>{/)
  return <p>it's {ok ? "x" : 'y'}</p>
} >>quote

start()
const settings = {
  a: 1,
}
"""

JAVASCRIPT = """\
function outer(x) { <<outer
  return x / 2 / "}".length
} >>outer
"""

GO = """\
package main

type Store struct { <<Store
\tname string
} >>Store

type Reader interface { <<Reader
\tRead() error
} >>Reader

func (s *Store) Save(v interface{}) struct{} { <<Store.Save
\tx := `
}`
\tr := '}'
\treturn struct{}{}
} >>Store.Save

func main() { <<main
} >>main
"""

RUST = """\
struct Store<'a> { <<Store
    name: &'a str,
} >>Store

impl<'a> std::fmt::Display for Wrapper<'a> { <<Wrapper
    #[inline] <<Wrapper.fmt
    fn fmt<'b>(&'b self) -> Result { <<
        let a = r#"} " }"#;
        let c = '{';
        Ok(())
    } >>Wrapper.fmt
} >>Wrapper
"""

C = """\
#include <stdio.h>

struct point { <<point
    int x;
}; >>point

static int <<add
add(int a, int b) <<
{
    printf("}%c", '}');
    return a + b;
} >>add

void Widget::draw() const { <<Widget.draw
    int big = 1'000'000;
    const char *raw = R"x(" } )x";
    if (big) {
        add(1, 2);
    }
} >>Widget.draw
"""

JAVA = """\
public class Store { <<Store
    public Store() { <<Store.Store
    } >>Store.Store

    @Override <<Store.names
    public Map<String, Integer> names(int a) throws IOException { <<
        String block = \"\"\"
            }
            \"\"\";
        return new HashMap<>() {{ put("}", a); }};
    } >>Store.names
} >>Store
"""

KOTLIN = """\
class Store(val name: String) { <<Store
    fun greet(): String { <<Store.greet
        return "hi ${name.map { "}" }} {"
    } >>Store.greet

    fun <T> List<T>.second(): T = this[1] <<Store.List.second >>Store.List.second
} >>Store

data class Point(val x: Int) <<Point >>Point

data class Size(val w: Int) <<Size >>Size

private object Origin { <<Origin
} >>Origin
"""

SQL = """\
-- CREATE TABLE ghost (x int);
CREATE TABLE IF NOT EXISTS app.users ( <<app.users
  note text DEFAULT 'a;b' -- ;
); >>app.users

create or replace materialized view "active users" as <<active users
select 1; >>active users

CREATE OR REPLACE FUNCTION bump() RETURNS int AS $$ <<bump
BEGIN
  RETURN 1;
END;
$$ LANGUAGE plpgsql; >>bump

CREATE VIEW v AS <<v
SELECT "a;b"
FROM t; >>v
"""


def clean(source: str) -> tuple[str, dict[str, tuple[int, int]]]:
    # a bare `<<` (no name) is a mark of emphasis in the sample, not an expectation
    text, ranges = marked(source.replace(" <<\n", "\n"))
    return text, ranges


@pytest.mark.parametrize(
    ("suffix", "source"),
    [
        (".py", PYTHON),
        (".swift", SWIFT),
        (".tsx", TYPESCRIPT),
        (".js", JAVASCRIPT),
        (".go", GO),
        (".rs", RUST),
        (".cpp", C),
        (".java", JAVA),
        (".kt", KOTLIN),
        (".sql", SQL),
    ],
)
def test_every_symbol_has_its_exact_lines(tmp_path, suffix, source):
    text, expected = clean(source)
    found = sr.symbols(tmp_path / f"sample{suffix}", text)
    got = {s.name: (s.start, s.end) for s in found}
    assert got == expected


def cli(*args, cwd):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, check=False
    )


def test_list_and_extract(tmp_path):
    (tmp_path / "a.py").write_text(clean(PYTHON)[0])
    listed = cli("--list", "a.py", cwd=tmp_path)
    assert listed.returncode == 0
    assert listed.stdout.splitlines() == [
        "5: class Store",
        "7: func Store.save",
        "12: func fetch",
        "13: func fetch.inner",
    ]
    out = cli("a.py", "save", cwd=tmp_path).stdout.splitlines()
    assert out == [
        "a.py:6-9",
        "6:     @property",
        "7:     def save(self):",
        '8:         text = "def not_me(): }"',
        "9:         return text",
    ]


def test_a_closed_pipe_is_no_traceback(tmp_path):
    (tmp_path / "a.py").write_text("def f():\n    pass\n" * 5000)
    run = subprocess.Popen(
        [sys.executable, str(SCRIPT), "--list", "a.py"],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    run.stdout.readline()
    run.stdout.close()
    assert run.stderr.read() == ""
    assert run.wait() == 0


def test_context_and_max_lines(tmp_path):
    (tmp_path / "a.py").write_text(clean(PYTHON)[0])
    out = cli("a.py", "Store.save", "--context", "1", "--max-lines", "2", cwd=tmp_path).stdout
    assert out.splitlines()[0] == "a.py:5-10"
    assert out.splitlines()[1] == "5: class Store:"
    assert out.splitlines()[-1] == "... 4 more lines: read a.py from line 7 to 10"


@pytest.mark.parametrize(
    ("name", "content", "symbol", "code"),
    [
        ("a.py", "def f(:\n", "f", 2),
        ("a.py", "x = 1\n", "f", 1),
        ("a.rb", "def f\nend\n", "f", 2),
    ],
)
def test_refusals(tmp_path, name, content, symbol, code):
    (tmp_path / name).write_text(content)
    result = cli(name, symbol, cwd=tmp_path)
    assert result.returncode == code
    assert result.stderr.startswith("smart_read:")


def test_a_missing_file_and_no_symbol(tmp_path):
    assert cli("--list", "gone.swift", cwd=tmp_path).returncode == 2
    assert cli("gone.swift", cwd=tmp_path).returncode == 2  # neither a symbol nor --list


@pytest.mark.parametrize(
    ("suffix", "unit"),
    [
        (".swift", 'struct S%d {\n  func f%d() {\n    let s = "}" // {\n  }\n}\n'),
        (".ts", "class S%d {\n  f%d(a: string) {\n    return `${a} }` // {\n  }\n}\n"),
        (".py", 'class S%d:\n    def f%d(self):\n        return "}"  # {\n'),
    ],
)
def test_a_600_kb_file_is_fast(tmp_path, suffix, unit):
    count = 600_000 // len(unit % (0, 0)) + 1
    text = "".join(unit % (i, i) for i in range(count))
    assert len(text) >= 590_000
    path = tmp_path / f"big{suffix}"
    started = time.perf_counter()
    found = sr.symbols(path, text)
    elapsed = time.perf_counter() - started
    assert len(found) == 2 * count
    assert elapsed < 2  # a loose bound for a loaded runner; the measured time is in the PR
