import pytest

from cortes.config import PASTA_SAIDA_PADRAO, Config, ErroConfig, carregar_config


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
    assert c.pasta_saida == PASTA_SAIDA_PADRAO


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


def test_repr_nao_vaza_chaves(tmp_path):
    p = _toml(tmp_path, 'groq_key = "segredo-g"\nopenai_key = "segredo-o"\nanthropic_key = "segredo-a"\n')
    texto = repr(carregar_config(p))
    for chave in ("segredo-g", "segredo-o", "segredo-a"):
        assert chave not in texto


@pytest.mark.parametrize(
    "campo, valor, esperado",
    [
        ("groq_key", "5", "texto"),
        ("openai_key", "true", "texto"),
        ("anthropic_key", '["segredo"]', "texto"),
        ("modelo", "3", "texto"),
        ("modelo", '""', "texto"),
        ("transcritor", '["groq"]', "texto"),
        ("pasta_saida", "5", "texto"),
        ("pasta_saida", '"  "', "texto"),
    ],
)
def test_tipo_errado(tmp_path, campo, valor, esperado):
    campos = {"groq_key": '"g"', "anthropic_key": '"a"', campo: valor}
    p = _toml(tmp_path, "".join(f"{k} = {v}\n" for k, v in campos.items()))
    with pytest.raises(ErroConfig) as e:
        carregar_config(p)
    assert campo in str(e.value)
    assert esperado in str(e.value)
    assert "segredo" not in str(e.value)


def test_pasta_saida_usuario_inexistente(tmp_path):
    p = _toml(tmp_path, 'groq_key = "g"\nanthropic_key = "a"\npasta_saida = "~usuario-que-nao-existe/x"\n')
    with pytest.raises(ErroConfig) as e:
        carregar_config(p)
    assert "pasta_saida" in str(e.value)


def test_chaves_opcionais_vazias(tmp_path):
    p = _toml(tmp_path, 'groq_key = "g"\nanthropic_key = "a"\nopenai_key = ""\n')
    assert carregar_config(p).openai_key is None


def test_transcritor_invalido_nao_vaza_valor(tmp_path):
    p = _toml(tmp_path, 'anthropic_key = "a"\ntranscritor = "gsk_segredo"\n')
    with pytest.raises(ErroConfig) as e:
        carregar_config(p)
    assert "transcritor" in str(e.value)
    assert "gsk_segredo" not in str(e.value)


def test_arquivo_fora_de_utf8(tmp_path):
    p = tmp_path / "config.toml"
    p.write_bytes('# configuração\ngroq_key = "g"\n'.encode("latin-1"))
    with pytest.raises(ErroConfig) as e:
        carregar_config(p)
    assert "UTF-8" in str(e.value)
