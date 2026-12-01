import pytest

from cortes.config import Config, ErroConfig, carregar_config


def _toml(tmp_path, conteudo):
    p = tmp_path / "config.toml"
    p.write_text(conteudo, encoding="utf-8")
    return p


def test_falta_chave_anthropic(tmp_path):
    p = _toml(tmp_path, 'groq_key = "g"\n')
    with pytest.raises(ErroConfig) as e:
        carregar_config(p)
    assert "anthropic" in str(e.value)


def test_padroes(tmp_path):
    p = _toml(tmp_path, 'groq_key = "g"\nanthropic_key = "a"\n')
    c = carregar_config(p)
    assert isinstance(c, Config)
    assert c.modelo == "claude-sonnet-5-5"
    assert c.transcritor == "groq"
    assert c.openai_key is None


def test_falta_chave_do_transcritor(tmp_path):
    p = _toml(tmp_path, 'anthropic_key = "a"\ntranscritor = "openai"\n')
    with pytest.raises(ErroConfig) as e:
        carregar_config(p)
    assert "openai" in str(e.value)


def test_transcritor_invalido(tmp_path):
    p = _toml(tmp_path, 'anthropic_key = "a"\ntranscritor = "x"\n')
    with pytest.raises(ErroConfig):
        carregar_config(p)


def test_arquivo_inexistente(tmp_path):
    with pytest.raises(ErroConfig):
        carregar_config(tmp_path / "nao-existe.toml")


def test_pasta_saida_personalizada(tmp_path):
    p = _toml(tmp_path, 'groq_key = "g"\nanthropic_key = "a"\npasta_saida = "~/x"\n')
    c = carregar_config(p)
    assert c.pasta_saida.name == "x"
    assert "~" not in str(c.pasta_saida)
