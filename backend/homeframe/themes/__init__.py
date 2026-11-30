"""Whole-world themes for the screens (ADMIN-UX-PLAN §8.2, §16.4).

A theme is data only: token values plus one choice on each closed axis of
variants. The runtime implements every variant once (frontend
runtime/css/themes/); a theme composes them. Nothing here is CSS: the server
turns a theme into custom-property values (derive.py) and attribute names, and
the panel writes them.
"""
