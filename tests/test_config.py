from sector_rotation.config import load_config


def test_project_config_has_eleven_distinct_sector_etfs() -> None:
    config = load_config("config/project.toml")

    assert len(config.universe) == 11
    assert config.benchmark == "SPY"
    assert config.benchmark not in config.universe
    assert set(config.fred_series) >= {"DGS2", "DGS10", "T10YIE", "NFCI"}
    assert config.minimum_history == 126
    assert config.fred_max_staleness["NFCI"] == 10
    assert config.fred_max_staleness["DGS10"] == 5
    assert config.security_master_path.name == "security_master.csv"
