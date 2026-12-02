"""Fumaça do app: todas as páginas abrem (administrador e militar) sem erro."""
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from sisescala import auth

RAIZ = Path(__file__).resolve().parent.parent
PAGINAS_GESTAO = ["painel", "escala", "papeletas", "devolucoes", "detalhe", "unificado", "regras", "verificar", "escalas", "militares",
                  "lancamentos", "calendario", "importar", "buscar", "acessos", "vinculos", "usuarios", "conta", "notificacoes"]
PAGINAS_MILITAR = ["painel", "escala", "papeletas", "devolucoes", "detalhe", "regras", "verificar", "escalas", "importar", "buscar",
                   "vinculos", "conta", "notificacoes"]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("SISESCALA_ARQUIVO", str(tmp_path / "d.json"))
    monkeypatch.setenv("SISESCALA_DEMO", "1")
    monkeypatch.setenv("SISESCALA_ADMIN_NIP", "admin")
    monkeypatch.setenv("SISESCALA_ADMIN_SENHA", "senha-admin-1")
    st.cache_resource.clear()
    at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=120).run()
    return at


def _texto(at, rotulo):
    return next(t for t in at.text_input if t.label == rotulo)


def _criar_admin(at):
    """O administrador nasce sozinho, com NIP e senha vindos do ambiente; só falta entrar."""
    _entrar(at, "admin", "senha-admin-1")


def _entrar(at, nip, senha):
    _texto(at, "NIP").input(nip)
    next(t for t in at.text_input if t.label == "Senha").input(senha)
    next(b for b in at.button if b.label == "Entrar").click().run()


def test_admin_automatico_entra_e_abre_todas_as_paginas(app):
    assert not app.exception
    _criar_admin(app)
    assert not app.exception and app.session_state["uid"] == "u1"
    for p in PAGINAS_GESTAO:
        app.switch_page(f"paginas/{p}.py").run()
        assert not app.exception, (p, [e.value for e in app.exception])


def test_pagina_da_previa_mostra_o_botao_pdf_no_topo(app):
    _criar_admin(app)
    app.switch_page("paginas/escala.py").run()
    assert not app.exception
    botoes = app.get("download_button")
    assert botoes and botoes[0].proto.label == "PDF"
    assert not any("PDF da prévia" in w.value for w in app.warning)


def test_paginas_do_militar_e_login(app):
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    u = auth.criar_usuario(ctx, "u1", "mil1", "Militar Um", "senha-mil-123", perfil="militar", militar_id="m1",
                           email="m@x.com", ramal="2345", celular="21988887777")
    app.run()                                          # grava
    del app.session_state["uid"]
    app.run()
    _entrar(app, "mil1", "senha-mil-123")
    assert app.session_state["uid"] == u.id and not app.exception
    for p in PAGINAS_MILITAR:
        app.switch_page(f"paginas/{p}.py").run()
        assert not app.exception, (p, [e.value for e in app.exception])


def test_senha_errada_nao_entra(app):
    _criar_admin(app)
    del app.session_state["uid"]
    app.run()
    _entrar(app, "admin", "errada")
    assert "uid" not in app.session_state and any("incorretos" in e.value for e in app.error)


def test_paginas_do_auxiliar_que_decide_papeletas_e_vinculos(app):
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.escala("per").auxiliares = ["m2"]
    auth.criar_usuario(ctx, "u1", "aux", "Auxiliar", "senha-aux-1234", perfil="militar", militar_id="m2",
                       email="a@x.com", ramal="2345", celular="21988887777")
    app.run()
    del app.session_state["uid"]
    app.run()
    _entrar(app, "aux", "senha-aux-1234")
    assert app.session_state["uid"] == "u2" and not app.exception
    for p in PAGINAS_MILITAR + ["vinculos"]:
        app.switch_page(f"paginas/{p}.py").run()
        assert not app.exception, (p, [e.value for e in app.exception])


def test_auxiliar_abre_a_pagina_de_lancamentos(app):
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.escala("per").auxiliares = ["m2"]
    auth.criar_usuario(ctx, "u1", "aux", "Auxiliar", "senha-aux-1234", perfil="militar", militar_id="m2",
                       email="a@x.com", ramal="2345", celular="21988887777")
    app.run()
    del app.session_state["uid"]
    app.run()
    _entrar(app, "aux", "senha-aux-1234")
    app.switch_page("paginas/lancamentos.py").run()
    assert not app.exception
    next(b for b in app.button if b.label == "Incluir").click().run()          # abre o pop-up de inclusão
    assert not app.exception
    assert next(s for s in app.selectbox if s.label == "1 · Escala").options          # só escalas em que ele decide
    militares = next(s for s in app.selectbox if s.label == "3 · Militar")
    assert "Militar 02" not in " ".join(militares.options) and "Militar 03" in " ".join(militares.options)   # sem ele mesmo


def test_admin_sem_senha_configurada_recebe_senha_provisoria_e_troca(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SISESCALA_ARQUIVO", str(tmp_path / "d.json"))
    monkeypatch.setenv("SISESCALA_DEMO", "1")
    monkeypatch.delenv("SISESCALA_ADMIN_NIP", raising=False)
    monkeypatch.delenv("SISESCALA_ADMIN_SENHA", raising=False)
    st.cache_resource.clear()
    at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=120).run()
    saida = capsys.readouterr().out
    assert "Senha provisória:" in saida
    provisoria = saida.split("Senha provisória:")[1].split()[0]
    _entrar(at, "admin", provisoria)
    assert not at.exception
    assert any(b.label == "Salvar senha" for b in at.button)           # troca obrigatória antes de usar
    next(t for t in at.text_input if t.label == "Senha provisória").input(provisoria)
    next(t for t in at.text_input if t.label == "Nova senha (8+)").input("nova-senha-99")
    next(t for t in at.text_input if t.label == "Repita a nova senha").input("nova-senha-99")
    next(b for b in at.button if b.label == "Salvar senha").click().run()
    assert not at.exception and not any(b.label == "Salvar senha" for b in at.button)


def test_cadastro_pelo_login_fica_pendente_e_admin_aprova(app):
    _texto(app, "NIP (somente números)").input("12345678")
    _texto(app, "OM").input("CAAML")
    _texto(app, "Nome completo").input("Fulano de Tal")
    _texto(app, "Nome de guerra").input("Fulano")
    _texto(app, "Posto ou graduação").input("2ºSG")
    _texto(app, "Especialidade").input("PL")
    next(t for t in app.text_input if t.key == "cad_senha").input("senha-fulano-1")
    _texto(app, "E-mail para contato").input("f@x.com")
    _texto(app, "Ramal").input("2345")
    next(t for t in app.text_input if t.key == "cad_cel").input("21988887777")
    next(b for b in app.button if b.label == "Solicitar cadastro").click().run()
    assert not app.exception and any("aprovação" in x.value for x in app.success)
    ctx = app.session_state["ctx"]
    novo = next(u for u in ctx.usuarios if u.login == "12345678")
    assert novo.situacao == "pendente" and novo.om == "CAAML"
    assert (novo.nome_guerra, novo.posto, novo.especialidade) == ("Fulano", "2ºSG", "PL")
    _entrar(app, "12345678", "senha-fulano-1")
    assert "uid" not in app.session_state                                # pendente não entra


def test_usuario_novo_sem_escala_abre_as_paginas_e_vira_detalhista_ao_criar(app):
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    adm = ctx.usuario("u1")
    novo = auth.cadastrar_se(ctx, "12345678", "Novo Usuário", "senha-nova-123", "n@x.com", "2345", "21988887777", om="CAAML", nome_guerra="Guerra", posto="CB")
    auth.aprovar_usuario(ctx, adm.id, novo.id)
    app.run()
    del app.session_state["uid"]
    app.run()
    _entrar(app, "12345678", "senha-nova-123")
    assert app.session_state["uid"] == novo.id and not app.exception
    for p in PAGINAS_MILITAR:
        app.switch_page(f"paginas/{p}.py").run()
        assert not app.exception, (p, [e.value for e in app.exception])
    from sisescala import gestao
    from sisescala.modelos import Escala, Pertinencia
    ctx = app.session_state["ctx"]
    ids = [m.id for m in ctx.militares[:4]]
    e = gestao.criar_escala(ctx, novo.id, Escala("ex", "Minha", membros=[Pertinencia(i) for i in ids]))
    app.run()
    for p in PAGINAS_GESTAO[:-4] + ["acessos"]:
        if p in ("usuarios",):
            continue
        app.switch_page(f"paginas/{p}.py").run()
        assert not app.exception, (p, [x.value for x in app.exception])


def test_deploy_novo_com_modulos_velhos_na_memoria_recarrega_sem_erro(app):
    """Simula o servidor que já tinha `sisescala` carregado de um deploy anterior (ImportError na nuvem)."""
    import sys
    guardados = {n: m for n, m in sys.modules.items() if n == "sisescala" or n.startswith("sisescala.")}
    assinatura = sys.modules["sisescala"]._assinatura
    try:
        _recarrega_modulos_velhos(app, sys)
    finally:                      # o app descarta e recarrega os módulos; devolve os originais para não afetar outros testes
        for n in [n for n in sys.modules if n == "sisescala" or n.startswith("sisescala.")]:
            del sys.modules[n]
        sys.modules.update(guardados)
        sys.modules["sisescala"]._assinatura = assinatura


def _recarrega_modulos_velhos(app, sys):
    _criar_admin(app)
    del sys.modules["sisescala"]._assinatura                          # deploy anterior: pacote sem assinatura
    sys.modules["sisescala"].__dict__.pop("x", None)                         # "módulos de outra versão do código"
    del sys.modules["sisescala.modelos"].PedidoAcesso                  # o que quebrava: classe nova ausente
    app.run()
    assert not app.exception
    assert hasattr(sys.modules["sisescala.modelos"], "PedidoAcesso")
    assert any(b.label == "Entrar" for b in app.button)                # sessão antiga descartada: pede login


def test_convite_de_vinculo_na_tela_detalhista_convida_e_usuario_aceita(app):
    from sisescala import vinculos as vc
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ana = auth.criar_usuario(ctx, "u1", "10000002", "Ana Souza", "senha-ana-1234", om="COPAB", email="a@x.com",
                             ramal="2345", celular="21988887777")
    alvo = next(m for m in ctx.militares if m.id not in {u.militar_id for u in ctx.usuarios})
    app.run()
    app.switch_page("paginas/vinculos.py").run()                       # admin (detalhista das escalas demo)
    assert not app.exception
    next(t for t in app.text_input if t.label == "Pesquisar usuário").input("ana").run()
    assert any("Ana Souza" in o for s in app.selectbox if s.label == "Usuário" for o in s.options)
    next(b for b in app.button if b.label == "Enviar convite").click().run()
    assert not app.exception and vc.convites_do_usuario(app.session_state["ctx"], ana.id)
    del app.session_state["uid"]
    app.run()
    _entrar(app, "10000002", "senha-ana-1234")
    app.switch_page("paginas/vinculos.py").run()
    assert not app.exception and any(b.label == "Aceitar convite" for b in app.button)
    c = vc.convites_do_usuario(app.session_state["ctx"], ana.id)[0]
    militar = app.session_state["ctx"].militar(c.militar_id)
    next(t for t in app.text_input if t.label == "Seu NIP" and t.key == f"cn_{c.id}").input(militar.nip or "")
    next(t for t in app.text_input if t.key == f"cp_{c.id}").input("1234")
    next(t for t in app.text_input if t.key == f"cq_{c.id}").input("1234")
    next(b for b in app.button if b.label == "Aceitar convite").click().run()
    assert not app.exception
    assert app.session_state["ctx"].usuario(ana.id).militar_id == militar.id


def test_tela_usuarios_mostra_desvincular_para_conta_vinculada(app):
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ana = auth.criar_usuario(ctx, "u1", "10000002", "Ana Souza", "senha-ana-1234", militar_id="m2")
    app.run()
    app.switch_page("paginas/usuarios.py").run()
    assert not app.exception
    sel = next(s for s in app.selectbox if s.label == "Conta")
    sel.select(ana.id).run()
    assert not app.exception
    assert any("vinculada ao militar" in c.value for c in app.caption)


def test_minha_conta_salva_nome_de_guerra_posto_e_especialidade(app):
    _criar_admin(app)
    app.switch_page("paginas/conta.py").run()
    assert not app.exception and any("Complete o seu cadastro" in w.value for w in app.warning)
    _texto(app, "Nome de guerra").input("Almirante")
    _texto(app, "Posto ou graduação").input("CMG")
    _texto(app, "Especialidade").input("MO")
    next(b for b in app.button if b.label == "Salvar meus dados").click().run()
    assert not app.exception
    u = app.session_state["ctx"].usuario("u1")
    assert (u.nome_guerra, u.posto, u.especialidade) == ("Almirante", "CMG", "MO")


def test_dialogo_de_lancamento_abre_troca_forcada_e_ajuste_do_dia_sem_erro(app):
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.escala("per").auxiliares = ["m2"]
    auth.criar_usuario(ctx, "u1", "aux", "Auxiliar", "senha-aux-1234", perfil="militar", militar_id="m2",
                       email="a@x.com", ramal="2345", celular="21988887777")
    app.run()
    del app.session_state["uid"]
    app.run()
    _entrar(app, "aux", "senha-aux-1234")
    app.switch_page("paginas/lancamentos.py").run()
    for tipo in ("troca_forcada", "ajuste_dia"):
        next(b for b in app.button if b.label == "Incluir").click().run()
        next(s for s in app.selectbox if s.label == "2 · O que lançar").set_value(tipo).run()
        assert not app.exception, (tipo, [e.value for e in app.exception])


def test_detalhe_enviar_para_assinatura_e_assinar_pelo_pin(app):
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.usuario("u1").pin_hash = auth.hash_pin("1234")
    app.switch_page("paginas/detalhe.py").run()
    assert not app.exception
    assert [b.proto.label for b in app.get("download_button")] == ["PDF sem assinatura"]
    next(b for b in app.button if b.label == "Enviar para assinatura").click().run()
    assert [d.status for d in ctx.detalhes_docs] == ["aberto"]
    app.switch_page("paginas/assinar.py").run()
    assert not app.exception, [e.value for e in app.exception]
    next(t for t in app.text_input if t.label == "Seu PIN").input("0000")
    next(b for b in app.button if b.label.startswith("Assinar como")).click().run()
    assert any("PIN incorreto" in e.value for e in app.error)
    next(t for t in app.text_input if t.label == "Seu PIN").input("1234")
    next(b for b in app.button if b.label.startswith("Assinar como")).click().run()
    assert [a.papel for a in ctx.assinaturas_detalhe] == ["detalhista"]
    app.switch_page("paginas/detalhe.py").run()                      # já dá para baixar com a assinatura de um só
    assert [b.proto.label for b in app.get("download_button")] == ["PDF sem assinatura", "PDF com as assinaturas já feitas (1 de 4)"]
    app.switch_page("paginas/verificar.py").run()
    next(t for t in app.text_input if t.label == "Código").input(ctx.assinaturas_detalhe[0].codigo[:20]).run()
    assert not app.exception and any("Assinatura autêntica" in x.value for x in app.success)


def test_encarregado_designado_recebe_aviso_ve_o_documento_e_assina(app):
    from sisescala import assinaturas as asn
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.usuario("u1").pin_hash = auth.hash_pin("1234")
    enc = auth.criar_usuario(ctx, "u1", "enc1", "Encarregado Um", "senha-enc-123", perfil="militar", militar_id="m1",
                             email="e@x.com", ramal="2345", celular="21988887777")
    enc.pin_hash = auth.hash_pin("4321")
    esc = ctx.escalas[0]
    asn.designar(ctx, "u1", esc.id, enc.id, "")
    app.switch_page("paginas/detalhe.py").run()
    next(b for b in app.button if b.label == "Enviar para assinatura").click().run()
    assert any(n.usuario_id == enc.id and n.tipo == "assinatura" for n in ctx.notificacoes)
    app.run()
    del app.session_state["uid"]
    app.run()
    _entrar(app, "enc1", "senha-enc-123")
    assert not app.exception
    app.switch_page("paginas/assinar.py").run()
    assert not app.exception, [e.value for e in app.exception]
    next(t for t in app.text_input if t.label == "Seu PIN").input("4321")
    next(b for b in app.button if b.label == "Assinar como Encarregado do Detalhe").click().run()
    assert [a.papel for a in app.session_state["ctx"].assinaturas_detalhe] == ["encarregado"]


def test_qr_code_abre_a_verificacao_publica_sem_login(app):
    """Sem entrar, a página /verificar (a do QR code) funciona e não pede login nem mostra NIP."""
    from sisescala import assinaturas as asn
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.usuario("u1").pin_hash = auth.hash_pin("1234")
    app.switch_page("paginas/detalhe.py").run()
    next(b for b in app.button if b.label == "Enviar para assinatura").click().run()
    app.switch_page("paginas/assinar.py").run()
    next(t for t in app.text_input if t.label == "Seu PIN").input("1234")
    next(b for b in app.button if b.label.startswith("Assinar como")).click().run()
    codigo = ctx.assinaturas_detalhe[0].codigo
    del app.session_state["uid"]
    app.run()
    assert any(b.label == "Entrar" for b in app.button)                              # deslogado: tela de login
    app.switch_page("publico/verificar.py").run()
    assert not app.exception, [e.value for e in app.exception]
    next(t for t in app.text_input if t.label == "Código").input(codigo).run()
    assert any("Assinatura autêntica" in x.value for x in app.success)
    nip = ctx.assinaturas_detalhe[0].nip
    htmls = " ".join(str(e.proto) for e in app.get("html"))
    assert "Assinado por" in htmls and f"NIP {nip}" not in htmls                      # sem login não se mostra o NIP


def test_app_usa_o_horario_de_brasilia(app):
    import time
    from datetime import datetime, timezone
    assert time.timezone == 3 * 3600                                    # UTC-3, mesmo com o servidor em UTC
    dif = datetime.now() - datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs(dif.total_seconds() + 3 * 3600) < 5                      # datetime.now() é o horário de Brasília


def test_detalhe_unificado_cria_junta_escalas_envia_e_a_autoridade_assina(app):
    from sisescala import conjuntos as cjs
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.usuario("u1").pin_hash = auth.hash_pin("1234")
    vice = auth.criar_usuario(ctx, "u1", "vice1", "Vice Um", "senha-vice-123", perfil="militar", email="v@x.com", ramal="2345",
                              celular="21988887777")
    vice.pin_hash = auth.hash_pin("4321")
    app.switch_page("paginas/unificado.py").run()
    assert not app.exception, [e.value for e in app.exception]
    cj = cjs.criar(ctx, "u1", "Escala de Serviço do Dia", [e.id for e in cjs.elegiveis(ctx, "u1")][:2])
    cj.ass_detalhista = "Fulano"
    from sisescala import assinaturas as asn
    asn.designar_conjunto(ctx, "u1", cj, "", "", vice.id)
    app.run()
    app.switch_page("paginas/unificado.py").run()
    assert not app.exception, [e.value for e in app.exception]
    assert [b.proto.label for b in app.get("download_button")][:1] == ["PDF sem assinatura"]
    next(b for b in app.button if b.label == "Enviar para assinatura").click().run()
    assert [(d.conjunto_id, d.escala_id, d.status) for d in ctx.detalhes_docs] == [(cj.id, "", "aberto")]
    assert any(n.usuario_id == vice.id and n.tipo == "assinatura" for n in ctx.notificacoes)
    del app.session_state["uid"]
    app.run()
    _entrar(app, "vice1", "senha-vice-123")
    app.switch_page("paginas/assinar.py").run()
    assert not app.exception, [e.value for e in app.exception]
    next(t for t in app.text_input if t.label == "Seu PIN").input("4321")
    next(b for b in app.button if b.label == "Assinar como Vice-Diretor").click().run()
    assert [a.papel for a in app.session_state["ctx"].assinaturas_detalhe] == ["vice_diretor"]


def test_autoridade_rejeita_com_motivo_obrigatorio_pela_pagina_e_detalhista_e_avisado(app):
    from sisescala import assinaturas as asn
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    ctx.usuario("u1").pin_hash = auth.hash_pin("1234")
    vice = auth.criar_usuario(ctx, "u1", "vice2", "Vice Dois", "senha-vice-123", perfil="militar", email="v@x.com", ramal="2345",
                              celular="21988887777")
    vice.pin_hash = auth.hash_pin("4321")
    asn.designar(ctx, "u1", ctx.escalas[0].id, "", vice.id)
    app.switch_page("paginas/detalhe.py").run()
    next(b for b in app.button if b.label == "Enviar para assinatura").click().run()
    del app.session_state["uid"]
    app.run()
    _entrar(app, "vice2", "senha-vice-123")
    app.switch_page("paginas/assinar.py").run()
    assert not app.exception, [e.value for e in app.exception]
    botao = next(b for b in app.button if b.label == "Rejeitar documento")
    assert botao.disabled                                                  # sem justificativa não rejeita
    next(t for t in app.text_area if t.label == "Motivo da rejeição (obrigatório)").input("Falta incluir o sentinela de reforço.").run()
    next(b for b in app.button if b.label == "Rejeitar documento").click().run()
    ctx = app.session_state["ctx"]
    assert [(d.status, d.motivo) for d in ctx.detalhes_docs] == [("rejeitado", "Falta incluir o sentinela de reforço.")]
    assert any(n.usuario_id == "u1" and "REJEITOU" in n.texto and "sentinela de reforço" in n.texto for n in ctx.notificacoes)


def test_paginas_abrem_com_escala_de_personalizacao_avancada(app):
    from sisescala.modelos import Quarto
    _criar_admin(app)
    ctx = app.session_state["ctx"]
    e = ctx.escalas[0]
    e.avancada, e.adv_turnos, e.distribuicao, e.rodizio_turnos = True, True, "um_por_turno", True
    e.quartos = [Quarto("06:00", "08:00", "1º", 1, 1), Quarto("12:00", "16:00", "2º", 1, 0), Quarto("16:00", "18:00", "3º", 1, 0, True)]
    e.adv_dias_semana, e.dias_semana = True, "0,1,2,3,4,5"
    app.run()
    for p in ("escala", "detalhe", "regras", "escalas", "unificado", "papeletas"):
        app.switch_page(f"paginas/{p}.py").run()
        assert not app.exception, (p, [x.value for x in app.exception])
