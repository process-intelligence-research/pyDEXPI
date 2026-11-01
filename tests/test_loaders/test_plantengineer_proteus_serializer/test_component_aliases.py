"""Tests for the PlantEngineer ComponentClass alias table."""

from pydexpi.loaders.plantengineer_proteus_serializer.component_aliases import (
    COMPONENT_CLASS_ALIASES,
    rewrite_component_classes,
    translate_component_class,
)


class TestTranslateComponentClass:
    """Tests for translate_component_class."""

    def test_unaliased_name_passes_through(self) -> None:
        """A name with no alias entry is returned unchanged."""
        assert translate_component_class("CentrifugalPump") == "CentrifugalPump"

    def test_aliased_name_is_translated(self, monkeypatch) -> None:
        """A name with an alias entry is translated to its DEXPI name."""
        monkeypatch.setitem(COMPONENT_CLASS_ALIASES, "PE_Pump", "CentrifugalPump")
        assert translate_component_class("PE_Pump") == "CentrifugalPump"


class TestRewriteComponentClasses:
    """Tests for rewrite_component_classes."""

    def test_rewrites_aliased_component_class_attributes(self, monkeypatch) -> None:
        """ComponentClass attributes with a registered alias are rewritten."""
        monkeypatch.setitem(COMPONENT_CLASS_ALIASES, "PE_Pump", "CentrifugalPump")
        xml_string = '<PlantModel><Equipment ID="eq1" ComponentClass="PE_Pump" /></PlantModel>'

        result = rewrite_component_classes(xml_string)

        assert 'ComponentClass="CentrifugalPump"' in result
        assert 'ComponentClass="PE_Pump"' not in result

    def test_leaves_unaliased_component_class_attributes_untouched(self) -> None:
        """ComponentClass attributes with no registered alias are left as-is."""
        xml_string = (
            '<PlantModel><Equipment ID="eq1" ComponentClass="CentrifugalPump" /></PlantModel>'
        )

        result = rewrite_component_classes(xml_string)

        assert 'ComponentClass="CentrifugalPump"' in result

    def test_leaves_elements_without_component_class_untouched(self) -> None:
        """Elements without a ComponentClass attribute are not modified."""
        xml_string = '<PlantModel><MetaData Is="x" /></PlantModel>'

        result = rewrite_component_classes(xml_string)

        assert 'Is="x"' in result
