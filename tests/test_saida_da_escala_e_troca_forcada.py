"""Saída da escala sem mexer no passado, e troca forçada lançada pelo detalhista (inclusive no lugar de uma dispensa)."""
from datetime import date, datetime, timedelta

import pytest

from sisescala import cadastro as cd
from sisescala import gestao
from sisescala import lancamentos as lc
from sisescala import papeletas as pp
from sisescala.modelos import *
from sisescala.motor import gerar
from sisescala.permissoes import PermissaoNegada
from sisescala.persistencia import de_tabelas, para_tabelas

D = date(2027, 3, 1)
AGORA = datetime(2027, 2, 1, 10, 0)


def mk(n=7, **kw):
    ms = [Militar(f"m{i}", f"M{i}", "CB", i) for i in range(1, n + 1)]
    esc = Escala("A", "Portaria", dono_id="u1", detalhista_id="m1", data_base=D,
                 membros=[Pertinencia(m.id) for m in ms], **kw)
    c = Contexto(ms, [esc], D, usuarios=[Usuario("u1", "Det", login="1", ativo=True, militar_id="m1")])
    c.numerar_escala(esc)
    return c


def quadro(c, dias=30):
    r = gerar(c, D + timedelta(days=dias))
    return {i: [(a.militar_id, a.papel, a.sigla) for a in r.dia(D + timedelta(days=i), "A").alocacoes]
            for i in range(dias)}


def quem(c, i, dias=30):
    r = gerar(c, D + timedelta(days=dias))
    return [a.militar_id for a in r.dia(D + timedelta(days=i), "A").efetivos]


# ------------------------------------------------------------------ saída da escala
def test_retirar_da_escala_nao_muda_o_passado():
    c = mk()
    antes = quadro(c)
    gestao.remover_militares(c, "u1", "A", ["m4"], a_partir_de=D + timedelta(days=10))
    depois = quadro(c)
    assert all(antes[i] == depois[i] for i in range(10))                     # passado idêntico
    assert all("m4" not in [m for m, _, _ in depois[i]] for i in range(10, 30))
    assert "m4" not in c.integrantes(c.escala("A"), D + timedelta(days=10))  # some da lista de militares
    assert c.saida(c.escala("A"), "m4") == D + timedelta(days=9)             # último dia na escala: a véspera


def test_tirar_e_por_de_volta_volta_ao_lugar_antigo_e_o_passado_continua():
    c = mk()
    antes = quadro(c)
    gestao.remover_militares(c, "u1", "A", ["m4"], a_partir_de=D + timedelta(days=10))
    gestao.adicionar_militares(c, "u1", "A", ["m4"], desde=D + timedelta(days=10))
    assert quadro(c) == antes                                                 # como se nada tivesse acontecido


def test_reordenar_a_antiguidade_mantem_quem_saiu_no_lugar_dele():
    c = mk()
    esc = c.escala("A")
    gestao.remover_militares(c, "u1", "A", ["m3"])                            # a partir de hoje
    atuais = c.integrantes(esc)
    assert "m3" not in atuais
    gestao.definir_ordem_da_escala(c, "u1", "A", list(reversed(atuais)))
    assert c.integrantes(esc) == list(reversed(atuais))
    assert c.ordem_na_escala(esc).index("m3") == 2                           # continua na 3ª posição da fila antiga


def test_apagar_de_vez_refaz_como_se_nunca_tivesse_estado():
    c = mk()
    gestao.remover_militares(c, "u1", "A", ["m4"], apagar=True)
    assert all(p.militar_id != "m4" for p in c.escala("A").membros)
    assert all("m4" not in quem(c, i) for i in range(30))


def test_persistencia_guarda_a_data_de_saida():
    c = mk()
    gestao.remover_militares(c, "u1", "A", ["m4"], a_partir_de=D + timedelta(days=10))
    c2 = de_tabelas(para_tabelas(c))
    assert c2.saida(c2.escala("A"), "m4") == D + timedelta(days=9)


# ------------------------------------------------------------------ troca forçada
def _servico_de(c, mid, depois_de=0):
    return next(D + timedelta(days=i) for i in range(depois_de, 30) if mid in quem(c, i))


def test_troca_forcada_vale_na_hora_com_tf_nos_dois_dias_e_remove_o_par():
    c = mk()
    dx, dy = _servico_de(c, "m3"), _servico_de(c, "m6")
    lc.lancar_troca_forcada(c, "u1", "A", "m3", dx, "m6", dy, "M3 em outro serviço", AGORA)
    r = gerar(c, D + timedelta(days=30))
    a_x = next(a for a in r.dia(dx, "A").efetivos)
    a_y = next(a for a in r.dia(dy, "A").efetivos)
    assert (a_x.militar_id, a_x.sigla) == ("m6", "SVÇ (TF)") and (a_y.militar_id, a_y.sigla) == ("m3", "SVÇ (TF)")
    assert "M3 em outro serviço" in a_x.obs
    c2 = de_tabelas(para_tabelas(c))                                          # grava e lê de volta
    assert [t.forcada for t in c2.trocas] == [True, True] and c2.trocas[0].grupo == c.trocas[0].grupo
    lc.remover(c, "u1", c.trocas[0])                                          # remove o par inteiro
    assert c.trocas == [] and dx in [D + timedelta(days=i) for i in range(30) if "m3" in quem(c, i)]


def test_troca_forcada_substitui_a_dispensa_do_dia():
    c = mk()
    dx, dy = _servico_de(c, "m3"), _servico_de(c, "m6")
    lc.lancar_dispensa_no_dia(c, "u1", Ocorrencia(dx, "A", "m3", "outro serviço"), AGORA)
    erros, avisos, disp = lc.validar_troca_forcada(c, c.escala("A"), "m3", dx, "m6", dy)
    assert not erros and disp and any("substituída" in a for a in avisos)
    lc.lancar_troca_forcada(c, "u1", "A", "m3", dx, "m6", dy, "vai dar na outra semana", AGORA)
    assert c.ocorrencias == []                                                # a dispensa saiu: não há devolução
    r = gerar(c, D + timedelta(days=30))
    assert [a.militar_id for a in r.dia(dx, "A").efetivos] == ["m6"]
    assert [a.militar_id for a in r.dia(dy, "A").efetivos] == ["m3"]
    assert not [d for d in r.devolucoes if d.militar_id == "m3"]


def test_troca_forcada_exige_motivo_permissao_e_nao_envolve_a_si_mesmo():
    c = mk(detalhista_escalavel=True)
    dx, dy = _servico_de(c, "m2"), _servico_de(c, "m5")
    with pytest.raises(ValueError, match="motivo"):
        lc.lancar_troca_forcada(c, "u1", "A", "m2", dx, "m5", dy, "  ", AGORA)
    c.usuarios.append(Usuario("u9", "Outro", login="9", ativo=True))
    with pytest.raises(PermissaoNegada):
        lc.lancar_troca_forcada(c, "u9", "A", "m2", dx, "m5", dy, "x", AGORA)
    d1 = _servico_de(c, "m1")
    with pytest.raises(PermissaoNegada, match="si mesmo"):
        lc.lancar_troca_forcada(c, "u1", "A", "m1", d1, "m5", dy, "x", AGORA)


def test_devolucao_lancada_como_troca_forcada_quita_a_devolucao():
    c = mk()
    d0 = _servico_de(c, "m3")
    lc.lancar_dispensa_no_dia(c, "u1", Ocorrencia(d0, "A", "m3", "baixa"), AGORA)
    r = gerar(c, D + timedelta(days=30))
    assert [x for x in pp.devolucoes_em_aberto(c, r, hoje=D) if x["devolucao"].militar_id == "m3"]
    d2 = next(D + timedelta(days=i) for i in range((d0 - D).days + 3, 30)
              if quem(c, i) and quem(c, i)[0] not in ("m3",))
    colega = quem(c, (d2 - D).days)[0]
    lc.lancar_devolucao_forcada(c, "u1", "A", "m3", d0, colega, d2, "decisão do detalhista", AGORA)
    r = gerar(c, D + timedelta(days=30))
    assert [a.sigla for a in r.dia(d2, "A").efetivos if a.militar_id == "m3"] == ["SVÇ (TF)"]
    assert not [x for x in pp.devolucoes_em_aberto(c, r, hoje=D) if x["devolucao"].militar_id == "m3"]
    with pytest.raises(ValueError, match="já foi lançada"):
        lc.lancar_devolucao_forcada(c, "u1", "A", "m3", d0, colega, d2, "de novo", AGORA)


# ------------------------------------------------------------------ numeração que casa os dois lados da troca
def _pares_validos(c, n):
    """n pares (x, dx, y, dy) de serviços normais que podem ser trocados entre si, sem repetir dias."""
    r = gerar(c, D + timedelta(days=30))
    serv = [(D + timedelta(days=i), r.dia(D + timedelta(days=i), "A").efetivos[0].militar_id) for i in range(25)
            if r.dia(D + timedelta(days=i), "A").efetivos]
    out, usados = [], set()
    for dx, x in serv:
        for dy, y in serv:
            if len(out) == n:
                return out
            if {dx, dy} & usados or x == y or dy <= dx:
                continue
            if not lc.validar_troca_forcada(c, c.escala("A"), x, dx, y, dy)[0]:
                out.append((x, dx, y, dy))
                usados |= {dx, dy}
    return out


def test_trocas_numeradas_casam_os_dois_lados_tf_e_t_contam_separado():
    c = mk()
    (x1, d1, y1, d2), (x2, d3, y2, d4), (x3, d5, y3, d6) = _pares_validos(c, 3)
    lc.lancar_troca_forcada(c, "u1", "A", x1, d1, y1, d2, "a", AGORA)
    lc.lancar_troca_forcada(c, "u1", "A", x2, d3, y2, d4, "b", AGORA)
    c.trocas += [Troca(d5, "A", x3, y3, True, True), Troca(d6, "A", y3, x3, True, True)]   # consensual solta
    r = gerar(c, D + timedelta(days=30))
    rot = lambda d: r.dia(d, "A").efetivos[0].rotulo  # noqa: E731
    assert rot(d1) == rot(d2) == "SVÇ (TF 1)"
    assert rot(d3) == rot(d4) == "SVÇ (TF 2)"
    assert rot(d5) == rot(d6) == "SVÇ (T 1)"
    assert r.dia(d1, "A").efetivos[0].sigla == "SVÇ (TF)"                     # a sigla base não muda (cores, filtros)
    from sisescala.previa import COR_RT_T, COR_RT_TF, COR_T, COR_TF, cor_da_sigla
    assert cor_da_sigla("SVÇ (TF 12)") == COR_TF and cor_da_sigla("SVÇ (T 1)") == COR_T
    assert cor_da_sigla("RT (T 3)") == COR_RT_T and cor_da_sigla("RT (TF 2)") == COR_RT_TF


# ------------------------------------------------------------------ âncora: ponto de partida que mantém o passado
def test_ancora_muda_a_fila_dali_em_diante_sem_mexer_no_passado():
    c = mk()
    antes = quadro(c)
    alvo = D + timedelta(days=10)
    primeiro = quem(c, 10)[0]
    outro = next(m for m in c.escalaveis(c.escala("A")) if m != primeiro)
    gestao.definir_ponto_de_partida(c, "u1", "A", alvo, {"corrida": outro}, manter_passado=True)
    depois = quadro(c)
    svc = lambda q, i: [x for x in q[i] if x[1] == "efetivo"]  # noqa: E731
    assert all(svc(antes, i) == svc(depois, i) for i in range(10))           # serviços do passado iguais
    assert all(antes[i] == depois[i] for i in range(8))                       # (só o retém da véspera segue a âncora)
    assert quem(c, 10) == [outro]                                             # da data em diante, a fila nova
    assert c.escala("A").data_base == D                                       # não recomeçou a escala
    c2 = de_tabelas(para_tabelas(c))                                          # grava e lê de volta
    assert [(a.data, a.fila, a.ultimo) for a in c2.escala("A").ancoras] == \
           [(a.data, a.fila, a.ultimo) for a in c.escala("A").ancoras]


# ------------------------------------------------------------------ ajuste do dia (substituição de mão única)
def test_ajuste_do_dia_troca_retem_casa_com_troca_lancada_e_remove_o_grupo():
    c = mk()
    (x, dx, y, dy), = _pares_validos(c, 1)
    lc.lancar_troca_forcada(c, "u1", "A", x, dx, y, dy, "a", AGORA)
    r = gerar(c, D + timedelta(days=30))
    rt = r.dia(dx, "A").retens[0].militar_id
    livre = next(m for m in c.escalaveis(c.escala("A"))
                 if m not in {a.militar_id for a in r.alocacoes_do_dia(dx)} and not lc.validar_substituicao(
                     c, c.escala("A"), dx, rt, m)[0])
    grupo = c.trocas[0].grupo
    assert lc.numeros_das_trocas(c, "A", D + timedelta(days=30))[grupo] == "TF 1"
    lc.lancar_substituicao(c, "u1", "A", dx, rt, livre, False, "retém do dia", grupo, AGORA)   # casa: vira TF
    r = gerar(c, D + timedelta(days=30))
    ret = r.dia(dx, "A").retens[0]
    assert (ret.militar_id, ret.rotulo) == (livre, "RT (TF 1)")
    lc.remover(c, "u1", c.trocas[0])                                          # sai a troca inteira
    assert c.trocas == []


def test_ajuste_do_dia_por_vontade_propria_vira_t_numerado_e_valida():
    c = mk()
    r = gerar(c, D + timedelta(days=30))
    d0 = next(D + timedelta(days=i) for i in range(30) if r.dia(D + timedelta(days=i), "A").efetivos)
    sai = r.dia(d0, "A").efetivos[0].militar_id
    ocup = {a.militar_id for a in r.alocacoes_do_dia(d0)}
    entra = next(m for m in c.escalaveis(c.escala("A")) if m not in ocup
                 and not lc.validar_substituicao(c, c.escala("A"), d0, sai, m)[0])
    with pytest.raises(ValueError, match="já está escalado"):
        lc.lancar_substituicao(c, "u1", "A", d0, sai, next(iter(ocup - {sai}), sai) if len(ocup) > 1 else sai,
                               False, "x", agora=AGORA)
    lc.lancar_substituicao(c, "u1", "A", d0, sai, entra, False, "combinaram entre si", agora=AGORA)
    a = gerar(c, D + timedelta(days=30)).dia(d0, "A").efetivos[0]
    assert (a.militar_id, a.rotulo) == (entra, "SVÇ (T 1)")


def test_retem_da_vespera_de_uma_ancora_e_quem_entra_no_dia_seguinte():
    c = mk()
    esc = c.escala("A")
    alvo = D + timedelta(days=10)
    while not quem(c, (alvo - D).days):                                       # próximo dia em que a escala funciona
        alvo += timedelta(days=1)
    vespera = max(D + timedelta(days=i) for i in range((alvo - D).days) if quem(c, i))
    natural = quem(c, (alvo - D).days)[0]
    outro = next(m for m in c.escalaveis(esc) if m not in (natural, quem(c, (vespera - D).days)[0]))
    gestao.definir_ponto_de_partida(c, "u1", "A", alvo, {"corrida": outro}, manter_passado=True)
    r = gerar(c, D + timedelta(days=30))
    ret = r.dia(vespera, "A").retens[0]
    assert (ret.militar_id, ret.sigla) == (outro, "RT")                       # retém normal, sem troca
    assert r.dia(alvo, "A").efetivos[0].militar_id == outro
