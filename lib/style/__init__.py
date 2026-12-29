# -*- coding: utf-8 -*-
"""Shared IN_TOOL WPF resources (IronPython / .NET Framework compatible)."""
from __future__ import unicode_literals

import os
from System import Uri, UriKind
from System.Windows import ResourceDictionary


def apply_wpf_theme(window):
    """Merge shared controls and palette after the window XAML has loaded."""
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), 'wpf.xaml'))
    source = Uri(path, UriKind.Absolute)
    # A window can safely call this twice, but no shared state crosses windows.
    for existing in window.Resources.MergedDictionaries:
        if existing.Source is not None and existing.Source.Equals(source):
            return existing
    dictionary = ResourceDictionary()
    dictionary.Source = source
    window.Resources.MergedDictionaries.Add(dictionary)
    return dictionary
