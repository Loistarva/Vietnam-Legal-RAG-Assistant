"""Repository tests, explicitly preferred over Python's stdlib ``test`` package.

CI's Python distribution includes its own regular ``test`` package. Without this
file, imports of shared helpers under ``test.summarization`` can resolve to the
stdlib package instead of this directory and fail during pytest collection.
"""
