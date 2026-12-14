import io

import pytest

from Nexa.nxlang import (
    ERROR_TYPES,
    ERR,
    CompileERR,
    EnvironmentERR,
    ImportERR,
    InternalERR,
    ModuleRegistry,
    ModuleERR,
    NameERR,
    NXLang,
    RuntimeERR,
    SyntaxERR,
    TypeERR,
    get_environment,
    list_environments,
)
from Nexa.nxlang.lexer import Lexer


def run(source, **kwargs):
    stream = io.StringIO()
    NXLang(stream=stream, **kwargs).run(source)
    return stream.getvalue()


# ---------------------------------------------------------------------------
# Error hierarchy
# ---------------------------------------------------------------------------


def test_error_hierarchy_root_and_kinds():
    for name in (
        "SyntaxERR",
        "CompileERR",
        "RuntimeERR",
        "ImportERR",
        "ModuleERR",
        "EnvironmentERR",
        "TypeERR",
        "NameERR",
        "InternalERR",
    ):
        cls = ERROR_TYPES[name]
        assert issubclass(cls, ERR)
        assert cls.kind == name
    assert ERR.kind == "ERR"


def test_error_carries_source_location():
    error = SyntaxERR("bad token", filename="main.nx", line=4, column=9)
    assert error.location == "main.nx:4:9"
    assert str(error) == "main.nx:4:9: bad token"
    assert error.format() == "SyntaxERR: main.nx:4:9: bad token"


# ---------------------------------------------------------------------------
# Execution basics
# ---------------------------------------------------------------------------


def test_print_writes_to_the_runtime_stream():
    assert run('print("hello")') == "hello\n"


def test_arguments_are_available_to_the_program():
    stream = io.StringIO()
    NXLang(stream=stream).run("print(args)", args=["one", "two"])
    assert stream.getvalue() == "['one', 'two']\n"


def test_comments_are_ignored():
    source = "// line comment\n# hash comment\nprint(\"ok\")  // trailing\n"
    assert run(source) == "ok\n"


def test_lexer_rejects_unknown_characters():
    with pytest.raises(SyntaxERR) as excinfo:
        Lexer("$", "bad.nx").tokenize()
    assert excinfo.value.filename == "bad.nx"


# ---------------------------------------------------------------------------
# throw / do / unless
# ---------------------------------------------------------------------------


def test_throw_is_handled_by_matching_do_block():
    source = """
do {
    throw(ERR("boom"))
}
unless ERR as e {
    print("handled")
}
"""
    assert run(source) == "handled\n"


def test_handler_receives_the_error_object():
    source = """
do {
    throw(ERR("boom"))
}
unless ERR as e {
    print(e)
}
"""
    assert "boom" in run(source)


def test_handlers_match_inherited_error_types():
    source = """
do {
    throw(SyntaxERR("bad syntax"))
}
unless ERR as e {
    print("caught by ERR")
}
"""
    assert run(source) == "caught by ERR\n"


def test_handler_can_match_a_concrete_error_type():
    source = """
do {
    throw(SyntaxERR("bad syntax"))
}
unless SyntaxERR as e {
    print("caught by SyntaxERR")
}
"""
    assert run(source) == "caught by SyntaxERR\n"


def test_first_matching_handler_wins():
    source = """
do {
    throw(SyntaxERR("bad syntax"))
}
unless CompileERR as e {
    print("wrong handler")
}
unless ERR as e {
    print("second handler")
}
"""
    assert run(source) == "second handler\n"


def test_unmatched_error_propagates_to_the_runtime():
    source = """
do {
    throw(SyntaxERR("bad syntax"))
}
unless CompileERR as e {
    print("wrong handler")
}
"""
    with pytest.raises(SyntaxERR):
        run(source)


def test_unhandled_error_propagates():
    with pytest.raises(ERR):
        run('throw(ERR("unhandled"))')


def test_throw_requires_an_error_object():
    with pytest.raises(TypeERR):
        run('throw("plain string")')


def test_unknown_handler_error_type_is_reported():
    source = """
do {
    throw(ERR("boom"))
}
unless NoSuchERR as e {
    print("never")
}
"""
    with pytest.raises(NameERR):
        run(source)


def test_syntax_error_reports_a_position():
    with pytest.raises(SyntaxERR) as excinfo:
        run("do {\n")
    assert excinfo.value.line == 2 or excinfo.value.line == 3
    assert excinfo.value.filename == "<nx>"


# ---------------------------------------------------------------------------
# Module inclusion
# ---------------------------------------------------------------------------


def test_regular_and_internal_modules_resolve():
    source = """
include <base_compiler> as bc
include <<_request_handler>> as rh
print("ok")
"""
    assert run(source) == "ok\n"


def test_missing_regular_module_raises_import_error():
    with pytest.raises(ImportERR, match="base_compiler_absent"):
        run("include <base_compiler_absent> as missing\n")


def test_missing_internal_module_raises_module_error():
    with pytest.raises(ModuleERR, match="_not_registered_"):
        run("include <<_not_registered_>> as missing\n")


def test_arglib_module_exposes_program_arguments():
    stream = io.StringIO()
    NXLang(stream=stream).run(
        'include <arglib> as al\nprint(al.parse())\nprint(al.Arg("ping"))\n',
        args=["ping", "pong"],
    )

    assert stream.getvalue() == "['ping', 'pong']\nTrue\n"


def test_member_call_on_missing_attribute_is_a_name_error():
    with pytest.raises(NameERR, match="al.missing"):
        run('include <arglib> as al\nprint(al.missing())\n')


def test_internal_modules_are_not_python_imports():
    with pytest.raises(ModuleERR):
        run("include <<os>> as target\n")


def test_custom_module_registry_is_used():
    registry = ModuleRegistry()
    registry.register("custom", exports={"kind": "custom"})
    stream = io.StringIO()
    NXLang(modules=registry, stream=stream).run('include <custom> as c\nprint("ok")')
    assert stream.getvalue() == "ok\n"


# ---------------------------------------------------------------------------
# Environments, files and compilation
# ---------------------------------------------------------------------------


def test_native_environment_is_the_default():
    assert get_environment().name == "nx"
    assert "nx" in list_environments()
    assert "py" in list_environments()


def test_python_environment_is_not_implemented_yet():
    with pytest.raises(EnvironmentERR):
        NXLang(environment="py").run("")


def test_unknown_environment_is_rejected():
    with pytest.raises(EnvironmentERR):
        NXLang(environment="rust")


def test_compile_returns_a_program_without_executing():
    compiled = NXLang().compile('print("never run")', filename="demo.nx")
    assert compiled.filename == "demo.nx"
    assert compiled.program.body


def test_run_file_executes_source(tmp_path):
    script = tmp_path / "main.nx"
    script.write_text('print("from-file")\n', encoding="utf-8")
    stream = io.StringIO()
    NXLang(stream=stream).run_file(script)
    assert stream.getvalue() == "from-file\n"


def test_run_file_rejects_non_nx_files(tmp_path):
    script = tmp_path / "main.txt"
    script.write_text("print('nope')\n", encoding="utf-8")
    with pytest.raises(ImportERR):
        NXLang().run_file(script)


def test_run_file_reports_missing_files(tmp_path):
    with pytest.raises(ImportERR):
        NXLang().run_file(tmp_path / "absent.nx")


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------


def test_cli_exec_runs_nxlang_file(tmp_path, monkeypatch, capsys):
    from Nexa.nexa import main as cli_main

    (tmp_path / "main.nx").write_text('print("from-cli")\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    exit_code = cli_main(["exec", "main"])
    output = capsys.readouterr().out

    assert exit_code == 0, output
    assert "from-cli" in output


def test_cli_exec_passes_arguments(tmp_path, monkeypatch, capsys):
    from Nexa.nexa import main as cli_main

    (tmp_path / "args.nx").write_text("print(args)\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    exit_code = cli_main(["exec", "args", "one", "two"])
    output = capsys.readouterr().out

    assert exit_code == 0, output
    assert "['one', 'two']" in output


def test_cli_exec_reports_missing_source(tmp_path, monkeypatch, capsys):
    from Nexa.nexa import main as cli_main

    monkeypatch.chdir(tmp_path)

    exit_code = cli_main(["exec", "missing.nx"])
    captured = capsys.readouterr()
    output = captured.out + captured.err

    assert exit_code == 1
    assert "not found" in output


def test_cli_exec_reports_nxlang_errors(tmp_path, monkeypatch, capsys):
    from Nexa.nexa import main as cli_main

    (tmp_path / "broken.nx").write_text('throw(ERR("nope"))\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    exit_code = cli_main(["exec", "broken"])
    captured = capsys.readouterr()
    output = captured.out + captured.err

    assert exit_code == 1
    assert "nope" in output


# ---------------------------------------------------------------------------
# User-defined functions
# ---------------------------------------------------------------------------


def test_ordinary_functions_are_declared_and_called():
    source = """
fn greet(name) {
    print("Hello", name)
}
greet("Buffy")
"""
    assert run(source) == "Hello Buffy\n"


def test_function_parameters_return_values_and_local_scopes():
    source = """
x = 1
fn add(a, b) {
    total = a + b
    return total
}
fn shadow() {
    x = 99
    return x
}
print(add(2, 3))
print(shadow())
print(x)
"""
    assert run(source) == "5\n99\n1\n"


def test_function_argument_count_is_validated():
    source = """
fn add(a, b) {
    return a + b
}
add(1)
"""
    with pytest.raises(TypeERR, match=r"add\(\) takes 2 argument"):
        run(source)


def test_recursive_functions_and_if_else():
    source = """
fn countdown(n) {
    if n <= 0 {
        return "done"
    } else {
        return countdown(n - 1)
    }
}
print(countdown(3))
"""
    assert run(source) == "done\n"


# ---------------------------------------------------------------------------
# Decorators
# ---------------------------------------------------------------------------


def test_alpha_decorator_declaration_and_beta_decoration():
    source = """
alpha fn init(func) {
    return func
}
beta fn x:init() {
    return "decorated"
}
print(x())
"""
    assert run(source) == "decorated\n"


def test_multiple_decorators_run_in_source_order():
    source = """
alpha fn mark(func, label) {
    fn wrapper() {
        print(label)
        return func()
    }
    return wrapper
}
beta fn greet:mark("first"), mark("second") {
    print("body")
}
greet()
"""
    assert run(source) == "first\nsecond\nbody\n"


def test_invalid_decorator_reference_is_reported():
    source = """
beta fn x:nope() {
    pass
}
"""
    with pytest.raises(NameERR, match="nope"):
        run(source)


# ---------------------------------------------------------------------------
# Classes, methods and class tools
# ---------------------------------------------------------------------------


def test_class_construction_and_instance_attributes():
    source = """
class Counter(self, start) {
    self.value = start
} {
    pass
}
c = Counter(5)
c.value = c.value + 2
print(c.value)
"""
    assert run(source) == "7\n"


def test_class_attributes_are_visible_through_class_and_instance():
    source = """
class C(self) {
    pass
} {
    count = 0
}
c = C()
print(C.count)
print(c.count)
"""
    assert run(source) == "0\n0\n"


def test_instance_methods_and_self_binding():
    source = """
class Counter(self) {
    self.value = 1
} {
    fn inc(self, amount) {
        self.value = self.value + amount
    }
}
c = Counter()
c.inc(4)
print(c.value)
print(Counter.inc(c, 1))
print(c.value)
"""
    assert run(source) == "5\nNone\n6\n"


def test_static_method_from_classtools():
    source = """
include <classtools> as ct

class main(self) {
    self.value = 1
} {
    fn main(arg):ct.staticmethod {
        return "fahhh"
    }
}
m = main()
print(m.main("x"))
print(main.main("y"))
"""
    assert run(source) == "fahhh\nfahhh\n"


def test_external_gamma_function_attaches_to_class():
    source = """
class eg(self) {
    pass
} {
    fn main(self) {
        print("Hello")
    }
}
gamma fn not_main:eg(self) {
    print("External method")
}
e = eg()
e.main()
e.not_main()
"""
    assert run(source) == "Hello\nExternal method\n"


def test_ct_add_operator_overloading():
    source = """
include <classtools> as ct

class main(self) {
    self.value = 1
} {
    fn add(self, other):ct.add {
        return int(self.value) + int(other)
    }
}
first = main()
second = main()
second.value = 4
result = first + second
print(result)
"""
    assert run(source) == "5\n"


def test_invalid_class_method_tool_is_reported():
    source = """
include <classtools> as ct

class C(self) {
    pass
} {
    fn broken(self):ct.nope {
        pass
    }
}
"""
    with pytest.raises(NameERR, match="ct.nope"):
        run(source)


def test_constructor_argument_count_is_validated():
    source = """
class Counter(self, start) {
    self.value = start
} {
    pass
}
Counter()
"""
    with pytest.raises(TypeERR, match=r"Counter\(\) takes 1 constructor argument"):
        run(source)


# ---------------------------------------------------------------------------
# Expanded classtools: operators, comparisons, conversions and protocols
# ---------------------------------------------------------------------------


def test_ct_sub_mul_div_mod_pow_and_matmul():
    source = """
include <classtools> as ct

class Number(self, value) {
    self.value = value
} {
    fn sub(self, other):ct.sub {
        return self.value - other.value
    }
    fn mul(self, other):ct.mul {
        return self.value * other.value
    }
    fn div(self, other):ct.div {
        return self.value / other.value
    }
    fn mod(self, other):ct.mod {
        return self.value % other.value
    }
    fn pow(self, other):ct.pow {
        return self.value ** other.value
    }
    fn matmul(self, other):ct.matmul {
        return self.value * 10 + other.value
    }
}

a = Number(10)
b = Number(4)
print(a - b, a * b, a / b, a % b, a ** b, a @ b)
"""
    assert run(source) == "6 40 2.5 2 10000 104\n"


def test_ct_comparison_tools():
    source = """
include <classtools> as ct

class Number(self, value) {
    self.value = value
} {
    fn eq(self, other):ct.eq {
        return self.value == other.value
    }
    fn ne(self, other):ct.ne {
        return self.value != other.value
    }
    fn lt(self, other):ct.lt {
        return self.value < other.value
    }
    fn le(self, other):ct.le {
        return self.value <= other.value
    }
    fn gt(self, other):ct.gt {
        return self.value > other.value
    }
    fn ge(self, other):ct.ge {
        return self.value >= other.value
    }
}

a = Number(2)
b = Number(3)
print(a == b, a != b, a < b, a <= b, a > b, a >= b)
"""
    assert run(source) == "False True True True False False\n"


def test_ct_neg_pos_and_invert():
    source = """
include <classtools> as ct

class Number(self, value) {
    self.value = value
} {
    fn neg(self):ct.neg {
        return -self.value
    }
    fn pos(self):ct.pos {
        return +self.value
    }
    fn invert(self):ct.invert {
        return ~self.value
    }
}

n = Number(5)
print(-n, +n, ~n)
"""
    assert run(source) == "-5 5 -6\n"


def test_ct_int_str_and_bool():
    source = """
include <classtools> as ct

class Number(self, value) {
    self.value = value
} {
    fn int(self):ct.int {
        return self.value
    }
    fn str(self):ct.str {
        return "Number(" + str(self.value) + ")"
    }
    fn bool(self):ct.bool {
        return self.value > 0
    }
}

n = Number(5)
print(int(n))
print(n)
print(str(n))
print(bool(n))
if n {
    print("truthy")
}
"""
    assert run(source) == "5\nNumber(5)\nNumber(5)\nTrue\ntruthy\n"


def test_ct_getitem_setitem_and_len():
    source = """
include <classtools> as ct

class Box(self) {
    self.items = [10, 20]
} {
    fn getitem(self, index):ct.getitem {
        return self.items[index]
    }
    fn setitem(self, index, value):ct.setitem {
        self.items[index] = value
    }
    fn len(self):ct.len {
        return 2
    }
}

box = Box()
print(box[0])
box[1] = 99
print(box[1])
print(len(box))
"""
    assert run(source) == "10\n99\n2\n"


def test_ct_contains_with_in_operator():
    source = """
include <classtools> as ct

class Bag(self, value) {
    self.value = value
} {
    fn contains(self, item):ct.contains {
        return item == self.value
    }
}

bag = Bag(3)
print(3 in bag)
print(4 in bag)
"""
    assert run(source) == "True\nFalse\n"


def test_ct_call_makes_instances_callable():
    source = """
include <classtools> as ct

class Adder(self, base) {
    self.base = base
} {
    fn call(self, value):ct.call {
        return self.base + value
    }
}

add = Adder(5)
print(add(3))
"""
    assert run(source) == "8\n"


def test_ct_iter_and_next_drive_the_protocol():
    source = """
include <classtools> as ct

class Counter(self) {
    self.current = 0
    self.limit = 2
} {
    fn iter(self):ct.iter {
        return self
    }
    fn next(self):ct.next {
        if self.current < self.limit {
            self.current = self.current + 1
            return self.current
        }
        return "done"
    }
}

counter = Counter()
print(next(counter))
print(next(counter))
print(next(iter(counter)))
"""
    assert run(source) == "1\n2\ndone\n"


def test_ct_repr_and_hash():
    source = """
include <classtools> as ct

class Number(self, value) {
    self.value = value
} {
    fn repr(self):ct.repr {
        return "Number(" + str(self.value) + ")"
    }
    fn hash(self):ct.hash {
        return self.value
    }
}

n = Number(7)
print(repr(n))
print(hash(n))
"""
    assert run(source) == "Number(7)\n7\n"


def test_ct_classmethod_binds_the_class_on_class_and_instance_access():
    source = """
include <classtools> as ct

class Widget(self) {
    self.value = 1
} {
    fn label(cls):ct.classmethod {
        return "widget"
    }
    fn build(cls):ct.classmethod {
        return cls()
    }
}

print(Widget.label())
w = Widget()
print(w.label())
print(w.build().value)
"""
    assert run(source) == "widget\nwidget\n1\n"


def test_ct_property_getter_and_setter():
    source = """
include <classtools> as ct

class Temperature(self) {
    self._value = 1
} {
    fn value(self):ct.property {
        return self._value
    }
    fn value_setter(self, value):ct.property {
        self._value = value * 2
    }
}

t = Temperature()
print(t.value)
t.value = 5
print(t.value)
"""
    assert run(source) == "1\n10\n"


def test_property_without_setter_rejects_assignment():
    source = """
include <classtools> as ct

class Temperature(self) {
    self._value = 1
} {
    fn value(self):ct.property {
        return self._value
    }
}

t = Temperature()
t.value = 5
"""
    with pytest.raises(TypeERR, match="has no setter"):
        run(source)


def test_missing_overload_raises_a_meaningful_type_error():
    source = """
class Plain(self) {
    pass
} {
    pass
}
print(Plain() + 1)
"""
    with pytest.raises(TypeERR, match="does not support operator"):
        run(source)


def test_incompatible_operand_types_raise_a_type_error():
    source = """
include <classtools> as ct

class Number(self, value) {
    self.value = value
} {
    fn add(self, other):ct.add {
        return self.value + other
    }
}

print(Number(1) + "x")
"""
    with pytest.raises(TypeERR, match="Operator"):
        run(source)


def test_class_tool_method_arity_is_validated_at_declaration():
    source = """
include <classtools> as ct

class Number(self) {
    pass
} {
    fn add(self):ct.add {
        return 1
    }
}
"""
    with pytest.raises(TypeERR, match=r"add\(\) must take 2"):
        run(source)


def test_class_tool_rejects_extra_decorator_arguments():
    source = """
include <classtools> as ct

class Number(self) {
    pass
} {
    fn add(self, other):ct.add(1) {
        return 1
    }
}
"""
    with pytest.raises(TypeERR, match="does not accept arguments"):
        run(source)


def test_operator_precedence_and_power_chaining():
    source = """
print(2 + 3 * 4)
print(2 ** 3 ** 2)
print(-2 ** 2)
print(10 - 3 - 2)
print(1 + 2 < 4)
"""
    assert run(source) == "14\n512\n-4\n5\nTrue\n"


def test_chained_comparisons_short_circuit_and_evaluate_pairwise():
    source = """
print(1 < 2 < 3)
print(3 < 2 < 1)
print(3 == 3 == 3)
print(1 < 2 > 1)
print(1 in [1, 2] in [[1, 2]])
"""
    assert run(source) == "True\nFalse\nTrue\nTrue\nTrue\n"
