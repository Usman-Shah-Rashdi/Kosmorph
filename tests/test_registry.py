import pytest

from kosmorph.core.contracts import TaskContext, TaskResult
from kosmorph.core.registry import ActionRegistry


def test_registry_register_lookup_search_and_unregister():
    reg = ActionRegistry()

    @reg.register(
        id="sample.convert",
        name="Sample Converter",
        category="Converters",
        description="Convert TXT to MD",
        input_extensions={".TXT"},
        output_formats=["md"],
        supports_dry_run=True,
    )
    def sample_handler(ctx: TaskContext) -> TaskResult:
        return TaskResult(success=True, message="ok")

    spec = reg.get("sample.convert")
    assert spec.input_extensions == {".txt"}
    assert spec.supports_dry_run is True
    assert reg.action_ids() == {"sample.convert"}

    with pytest.raises(ValueError, match="already registered"):
        reg.register(id="sample.convert", name="Dup", category="Converters")(sample_handler)

    with pytest.raises(KeyError, match="Unknown Kosmorph action"):
        reg.get("missing.action")

    assert len(reg.matching_actions({".txt"})) == 1
    assert reg.matching_actions(set()) == []
    assert reg.matching_actions({".pdf"}) == []
    assert len(reg.search("markdown")) == 0
    assert len(reg.search("convert")) == 1
    assert len(reg.search("")) == 1

    assert reg.unregister("sample.convert") is True
    assert reg.unregister("sample.convert") is False
    assert reg.all_actions() == []
