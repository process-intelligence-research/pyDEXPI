"""How validation messages name the objects they refer to.

:func:`referenced_object_name` and :func:`distinct_object_names` live in
:mod:`pydexpi.toolkits.display_name`, beside the display names they build on, since messages
outside validation use them too. They are re-exported here so the rules that import them from
this module keep working.
"""

from pydexpi.toolkits.display_name import distinct_object_names, referenced_object_name

__all__ = ["distinct_object_names", "referenced_object_name"]
