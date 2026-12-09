"""The module the classes a profile declares name as theirs; it holds none of them.

They are made by `pydexpi.profiles.classes` when a profile is loaded into a registry, and are
reached through the registry, never imported from here. An object of one pickles by its class's
key, which a process rebuilds the class from (see `pydexpi.profiles.classes`).
"""
