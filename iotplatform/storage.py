from whitenoise.storage import CompressedManifestStaticFilesStorage


class StaticFilesStorage(CompressedManifestStaticFilesStorage):
    """WhiteNoise's compressed, content-hashed storage, minus one rewrite.

    Django rewrites "//# sourceMappingURL=..." comments in JavaScript files and
    fails if the .map file is missing. The vendored Chart.js ends with such a
    comment, but only chart.umd.min.js itself is shipped (unmodified, so its
    checksum stays verifiable). Skipping the JavaScript patterns avoids the
    error; CSS files (and the font URL in them) are still rewritten.
    """

    patterns = tuple(
        (glob, rules)
        for glob, rules in CompressedManifestStaticFilesStorage.patterns
        if glob != "*.js"
    )
