"""Read-only replay for the Estonia ops and explain diagnostics."""

from lawvm.estonia.replay import EEPitResult


def replay_ee_diagnostic(
    base_id: str,
    *,
    oracle_id: str,
    as_of: str = "",
    verbose: bool = False,
) -> EEPitResult:
    """Resolve an omitted cutoff from the oracle, then replay on the same archive."""
    import lawvm.estonia.acquisition  # noqa: F401  # Install the RT source adapter for standalone callers.
    from lawvm.estonia.fetch import extract_effective_date, fetch_rt_xml, open_rt_archive
    from lawvm.estonia.replay import replay_ee_to_pit

    with open_rt_archive(readonly=True) as archive:
        if not as_of:
            oracle_xml = fetch_rt_xml(oracle_id, archive=archive)
            as_of = extract_effective_date(oracle_xml) or "9999-12-31"
        return replay_ee_to_pit(
            base_id,
            as_of,
            archive=archive,
            oracle_id=oracle_id or None,
            verbose=verbose,
        )
