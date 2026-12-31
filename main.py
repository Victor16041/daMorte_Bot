import json
import random
import tempfile
import discord
from discord.ext import commands
from discord import app_commands
from discord.ext import tasks
import itertools
import logging
from dotenv import load_dotenv
import os
from discord import File
from easy_pil import Editor, load_image_async, Font
from groq import Groq
import asyncio
import boto3

load_dotenv()

with open("kaynewest.json", "r", encoding="utf-8") as f:
    kanye_data = json.load(f)
with open("letrakayne.json", "r", encoding="utf-8") as f:
    lyrics_data = json.load(f)
with open("clipes.json", "r", encoding="utf-8") as f:
    clipes_data = json.load(f)

FFMPEG_LOCAL = os.path.join(os.path.dirname(__file__), "bin", "ffmpeg", "ffmpeg.exe")
FFMPEG = FFMPEG_LOCAL if os.name == "nt" and os.path.exists(FFMPEG_LOCAL) else "ffmpeg"
PASTA4 = os.path.join(tempfile.gettempdir(), "musicas")

token = os.getenv("DISCORD_TOKEN2")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

s3_client = boto3.client(
    "s3",
    endpoint_url=os.getenv("BUCKET_ENDPOINT"),
    aws_access_key_id=os.getenv("BUCKET_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("BUCKET_SECRET_ACCESS_KEY"),
    region_name=os.getenv("BUCKET_REGION"),
)
bucket_name = os.getenv("BUCKET")

music_queues = {}
music_paused = {}


def get_queue(guild_id):
    if guild_id not in music_queues:
        music_queues[guild_id] = []
    return music_queues[guild_id]


def _baixar_todas_as_musicas_sync():
    os.makedirs(PASTA4, exist_ok=True)

    print(f"[S3] Bucket: {bucket_name}")
    print(f"[S3] Pasta de destino: {PASTA4}")

    paginator = s3_client.get_paginator("list_objects_v2")
    quantidade = 0

    for pagina in paginator.paginate(Bucket=bucket_name):
        for obj in pagina.get("Contents", []):
            chave = obj["Key"]

            if chave.endswith("/"):
                continue

            # Remove possíveis pastas do caminho original
            nome_arquivo = os.path.basename(chave.rstrip("/"))
            destino = os.path.join(PASTA4, nome_arquivo)

            print(f"[S3] Encontrado: {chave}")

            s3_client.download_file(
                bucket_name,
                chave,
                destino
            )

            print(f"[S3] Baixado: {destino}")
            print(f"[S3] Arquivo existe: {os.path.isfile(destino)}")

            quantidade += 1

    print(f"[S3] Total de arquivos baixados: {quantidade}")


async def baixar_todas_as_musicas():
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _baixar_todas_as_musicas_sync)


async def tocar(interaction, arquivo, nome):
    try:
        canal = interaction.user.voice.channel
        if canal is None:
            await interaction.response.send_message("Entre numa call antes")
            return

        vc = interaction.guild.voice_client
        if vc is None:
            vc = await canal.connect()

        guild_id = interaction.guild.id
        fila = get_queue(guild_id)

        if vc.is_playing() or vc.is_paused():
            fila.append((arquivo, nome))
            await interaction.response.send_message(f"Tocando {nome}")
            return

        def tocar_proxima(error=None):
            fila = get_queue(guild_id)
            if fila:
                prox_arquivo, prox_nome = fila.pop(0)
                caminho = os.path.join(PASTA4, prox_arquivo)
                vc.play(
                    discord.FFmpegPCMAudio(caminho, executable=FFMPEG),
                    after=tocar_proxima
                )

        caminho = os.path.join(PASTA4, arquivo)
        vc.play(
            discord.FFmpegPCMAudio(caminho, executable=FFMPEG),
            after=tocar_proxima
        )
        await interaction.response.send_message(f"Tocando {nome}")

    except Exception as e:
        await interaction.response.send_message(f"Erro: {e}")


class ControlesMixin(discord.ui.View):

    @discord.ui.button(label="Pause / Resume", style=discord.ButtonStyle.green, row=4)
    async def pauseresume(self, interaction, button):
        vc = interaction.guild.voice_client
        if vc is None:
            await interaction.response.send_message("Não tô em call nenhuma")
            return
        if vc.is_paused():
            vc.resume()
            await interaction.response.send_message("Resumido")
        elif vc.is_playing():
            vc.pause()
            await interaction.response.send_message("Pausado")
        else:
            await interaction.response.send_message("Não tô tocando nada")

    @discord.ui.button(label="Pular", style=discord.ButtonStyle.green, row=4)
    async def pular(self, interaction, button):
        vc = interaction.guild.voice_client
        if vc is None or (not vc.is_playing() and not vc.is_paused()):
            await interaction.response.send_message("Não tô tocando nada")
            return
        vc.stop()
        await interaction.response.send_message("Pulado")

    @discord.ui.button(label="Ver Fila", style=discord.ButtonStyle.green, row=4)
    async def verfila(self, interaction, button):
        fila = get_queue(interaction.guild.id)
        if not fila:
            await interaction.response.send_message("Fila vazia")
            return
        lista = "\n".join([f"{i+1}. {nome}" for i, (_, nome) in enumerate(fila)])
        await interaction.response.send_message(f"Fila:\n{lista}")

    @discord.ui.button(label="Desconectar", style=discord.ButtonStyle.red, row=4)
    async def desconectar(self, interaction, button):
        vc = interaction.guild.voice_client
        if vc is None:
            await interaction.response.send_message("Vc não está em uma call")
            return
        music_queues.pop(interaction.guild.id, None)
        await vc.disconnect()
        await interaction.response.send_message("Adeus")

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.red, row=4)
    async def voltar(self, interaction, button):
        await interaction.response.edit_message(view=Musicas())

    @discord.ui.button(label="Aleatório", style=discord.ButtonStyle.green, row=3)
    async def aleatorio(self, interaction, button):
        vc = interaction.guild.voice_client
        if vc is None or (not vc.is_playing() and not vc.is_paused()):
            await interaction.response.send_message("Não tô tocando nada")
            return
        fila = get_queue(interaction.guild.id)
        if not fila:
            await interaction.response.send_message("Fila vazia")
            return
        random.shuffle(fila)
        await interaction.response.send_message("Fila embaralhada")


class Musicas(discord.ui.View):

    @discord.ui.button(label="Dentro do Daniel", style=discord.ButtonStyle.blurple)
    async def dentrodaniel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(view=DentroDaniel())

    @discord.ui.button(label="Besto Friendo", style=discord.ButtonStyle.green)
    async def bestofriendo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(view=BestoFriendo())

    @discord.ui.button(label="Fora do Daniel", style=discord.ButtonStyle.gray)
    async def foradaniel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(view=ForaDaniel())

    @discord.ui.button(label="da Morte: Renascimento", style=discord.ButtonStyle.red)
    async def renascimento(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(view=daMorteRenascimento())


class DentroDaniel(ControlesMixin):

    @discord.ui.button(label="Estevão o Filme", style=discord.ButtonStyle.blurple, row=0)
    async def estevaoofilme(self, interaction, button):
        await tocar(interaction, "estevao_o_filme.mp3", "Estevão o Filme")

    @discord.ui.button(label="Victor Tiltando", style=discord.ButtonStyle.blurple, row=0)
    async def victortiltando(self, interaction, button):
        await tocar(interaction, "victor_tiltando.mp3", "Victor Tiltando")

    @discord.ui.button(label="Dentro do Daniel", style=discord.ButtonStyle.blurple, row=0)
    async def dentrododaniel(self, interaction, button):
        await tocar(interaction, "dentro_do_daniel.mp3", "Dentro do Daniel")

    @discord.ui.button(label="Leonardo Cibernético", style=discord.ButtonStyle.blurple, row=0)
    async def leonardocibernetico(self, interaction, button):
        await tocar(interaction, "leonardo_cibernetico.mp3", "Leonardo Cibernético")

    @discord.ui.button(label="Todas as Músicas", style=discord.ButtonStyle.blurple, row=1)
    async def todasasmusicas(self, interaction, button):
        try:
            canal = interaction.user.voice.channel
            if canal is None:
                await interaction.response.send_message("Entra em um canal de voz primeiro!")
                return
            vc = interaction.guild.voice_client
            if vc is None:
                vc = await canal.connect()

            musicas = [
                "estevao_o_filme.mp3", "victor_tiltando.mp3",
                "dentro_do_daniel.mp3", "leonardo_cibernetico.mp3"
            ]

            await interaction.response.send_message("Tocando todas as músicas")

            def tocar_proxima(indice):
                if indice >= len(musicas):
                    return
                caminho = os.path.join(PASTA4, musicas[indice])
                vc.play(
                    discord.FFmpegPCMAudio(caminho, executable=FFMPEG),
                    after=lambda e: tocar_proxima(indice + 1)
                )

            tocar_proxima(0)
        except Exception as e:
            await interaction.response.send_message(f"Erro: {e}")


class BestoFriendo(ControlesMixin):

    @discord.ui.button(label="A Surpresa", style=discord.ButtonStyle.blurple, row=0)
    async def asurpresa(self, interaction, button):
        await tocar(interaction, "a_surpresa.mp3", "A Surpresa")

    @discord.ui.button(label="Noss-", style=discord.ButtonStyle.blurple, row=0)
    async def noss(self, interaction, button):
        await tocar(interaction, "noss.mp3", "Noss-")

    @discord.ui.button(label="DANIEL.EXE", style=discord.ButtonStyle.blurple, row=0)
    async def danielexe(self, interaction, button):
        await tocar(interaction, "daniel_exe.mp3", "DANIEL.EXE")

    @discord.ui.button(label="Tangerina, o caos", style=discord.ButtonStyle.blurple, row=0)
    async def tangerinaocaos(self, interaction, button):
        await tocar(interaction, "tangerina_o_caos.mp3", "Tangerina, o caos")

    @discord.ui.button(label="O Império de Arthur", style=discord.ButtonStyle.blurple, row=0)
    async def imperiodearthur(self, interaction, button):
        await tocar(interaction, "imperio_de_arthur.mp3", "O Império de Arthur")

    @discord.ui.button(label="VINICIUS OTÁRIO", style=discord.ButtonStyle.blurple, row=1)
    async def viniciusotario(self, interaction, button):
        await tocar(interaction, "vinicius_otario.mp3", "VINICIUS OTÁRIO")

    @discord.ui.button(label="A voz que Matou", style=discord.ButtonStyle.blurple, row=1)
    async def vozquematou(self, interaction, button):
        await tocar(interaction, "a_voz_que_matou.mp3", "A voz que Matou")

    @discord.ui.button(label="Ceninha de Impostor", style=discord.ButtonStyle.blurple, row=1)
    async def ceninhadeimpostor(self, interaction, button):
        await tocar(interaction, "ceninha_de_impostor.mp3", "Ceninha de Impostor")

    @discord.ui.button(label="Lâmpada Queimada", style=discord.ButtonStyle.blurple, row=1)
    async def lampadaqueimada(self, interaction, button):
        await tocar(interaction, "lampada_queimada.mp3", "Lâmpada Queimada")

    @discord.ui.button(label="Syncopado e Desengonçado", style=discord.ButtonStyle.blurple, row=1)
    async def syncopadoedesengoncado(self, interaction, button):
        await tocar(interaction, "syncopado_e_desengoncado.mp3", "Syncopado e Desengonçado")

    @discord.ui.button(label="Todas as Músicas", style=discord.ButtonStyle.blurple, row=2)
    async def todasasmusicas(self, interaction, button):
        try:
            canal = interaction.user.voice.channel
            if canal is None:
                await interaction.response.send_message("Entra em um canal de voz primeiro!")
                return
            vc = interaction.guild.voice_client
            if vc is None:
                vc = await canal.connect()

            musicas = [
                "a_surpresa.mp3", "noss.mp3", "daniel_exe.mp3", "tangerina_o_caos.mp3",
                "imperio_de_arthur.mp3", "vinicius_otario.mp3", "a_voz_que_matou.mp3",
                "ceninha_de_impostor.mp3", "lampada_queimada.mp3", "syncopado_e_desengoncado.mp3"
            ]

            await interaction.response.send_message("Tocando todas as músicas")

            def tocar_proxima(indice):
                if indice >= len(musicas):
                    return
                caminho = os.path.join(PASTA4, musicas[indice])
                vc.play(
                    discord.FFmpegPCMAudio(caminho, executable=FFMPEG),
                    after=lambda e: tocar_proxima(indice + 1)
                )

            tocar_proxima(0)
        except Exception as e:
            await interaction.response.send_message(f"Erro: {e}")


class ForaDaniel(ControlesMixin):

    @discord.ui.button(label="Excuse me, Destiny", style=discord.ButtonStyle.blurple, row=0)
    async def excusemedestiny(self, interaction, button):
        await tocar(interaction, "excuse_me_destiny.mp3", "Excuse me, Destiny")

    @discord.ui.button(label="Besto Friendo", style=discord.ButtonStyle.blurple, row=0)
    async def bestofriendo(self, interaction, button):
        await tocar(interaction, "besto_friendo.mp3", "Besto Friendo")

    @discord.ui.button(label="Daniel x Arthur", style=discord.ButtonStyle.blurple, row=0)
    async def danielxarthur(self, interaction, button):
        await tocar(interaction, "daniel_x_arthur.mp3", "Daniel x Arthur")

    @discord.ui.button(label="Fora do Daniel", style=discord.ButtonStyle.blurple, row=0)
    async def foradodaniel(self, interaction, button):
        await tocar(interaction, "fora_do_daniel.mp3", "Fora do Daniel")

    @discord.ui.button(label="Syncopado & Caótico", style=discord.ButtonStyle.blurple, row=0)
    async def syncopadoecaotico(self, interaction, button):
        await tocar(interaction, "syncopado_e_caotico.mp3", "Syncopado & Caótico")

    @discord.ui.button(label="Leonardo Coloquial", style=discord.ButtonStyle.blurple, row=1)
    async def leonardocoloquial(self, interaction, button):
        await tocar(interaction, "leonardo_coloquial.mp3", "Leonardo Coloquial")

    @discord.ui.button(label="Victor no Controle", style=discord.ButtonStyle.blurple, row=1)
    async def victornocontrole(self, interaction, button):
        await tocar(interaction, "victor_no_controle.mp3", "Victor no Controle")

    @discord.ui.button(label="William Style", style=discord.ButtonStyle.blurple, row=1)
    async def williamstyle(self, interaction, button):
        await tocar(interaction, "william_style.mp3", "William Style")

    @discord.ui.button(label="William, o guerreiro da Matemática", style=discord.ButtonStyle.blurple, row=1)
    async def williamguerreiro(self, interaction, button):
        await tocar(interaction, "william_o_guerreiro.mp3", "William, o guerreiro da Matemática")

    @discord.ui.button(label="Todas as Músicas", style=discord.ButtonStyle.blurple, row=2)
    async def todasasmusicas(self, interaction, button):
        try:
            canal = interaction.user.voice.channel
            if canal is None:
                await interaction.response.send_message("Entra em um canal de voz primeiro!")
                return
            vc = interaction.guild.voice_client
            if vc is None:
                vc = await canal.connect()

            musicas = [
                "excuse_me_destiny.mp3", "besto_friendo.mp3", "daniel_x_arthur.mp3",
                "fora_do_daniel.mp3", "syncopado_e_caotico.mp3", "leonardo_coloquial.mp3",
                "victor_no_controle.mp3", "william_style.mp3", "william_o_guerreiro.mp3"
            ]

            await interaction.response.send_message("Tocando todas as músicas")

            def tocar_proxima(indice):
                if indice >= len(musicas):
                    return
                caminho = os.path.join(PASTA4, musicas[indice])
                vc.play(
                    discord.FFmpegPCMAudio(caminho, executable=FFMPEG),
                    after=lambda e: tocar_proxima(indice + 1)
                )

            tocar_proxima(0)
        except Exception as e:
            await interaction.response.send_message(f"Erro: {e}")


class daMorteRenascimento(ControlesMixin):

    @discord.ui.button(label="A Arma se Foi", style=discord.ButtonStyle.blurple, row=0)
    async def aarmasefoi(self, interaction, button):
        await tocar(interaction, "a_arma_se_foi.mp3", "A Arma se Foi")

    @discord.ui.button(label="Arthur das Aventuras", style=discord.ButtonStyle.blurple, row=0)
    async def arthurdasaventuras(self, interaction, button):
        await tocar(interaction, "arthur_das_aventuras.mp3", "Arthur das Aventuras")

    @discord.ui.button(label="Arthur in Blue", style=discord.ButtonStyle.blurple, row=0)
    async def arthurinblue(self, interaction, button):
        await tocar(interaction, "arthur_in_blue.mp3", "Arthur in Blue")

    @discord.ui.button(label="Baile do Colapso", style=discord.ButtonStyle.blurple, row=0)
    async def bailedocolapso(self, interaction, button):
        await tocar(interaction, "baile_do_colapso.mp3", "Baile do Colapso")

    @discord.ui.button(label="Balada Busológica", style=discord.ButtonStyle.blurple, row=0)
    async def baladabusologica(self, interaction, button):
        await tocar(interaction, "balada_busologica.mp3", "Balada Busológica")

    @discord.ui.button(label="Besto Friendo Malevolência", style=discord.ButtonStyle.blurple, row=1)
    async def bestofriendomalevolencia(self, interaction, button):
        await tocar(interaction, "besto_friendo_malevolencia.mp3", "Besto Friendo Malevolência")

    @discord.ui.button(label="Dancin Alone", style=discord.ButtonStyle.blurple, row=1)
    async def dancinalone(self, interaction, button):
        await tocar(interaction, "dancin_alone.mp3", "Dancin Alone")

    @discord.ui.button(label="Daniel e Leonardo", style=discord.ButtonStyle.blurple, row=1)
    async def danieleleonardo(self, interaction, button):
        await tocar(interaction, "daniel_e_leonardo.mp3", "Daniel e Leonardo")

    @discord.ui.button(label="Difunto em Mi", style=discord.ButtonStyle.blurple, row=1)
    async def difuntoemmi(self, interaction, button):
        await tocar(interaction, "difunto_em_mi.mp3", "Difunto em Mi")

    @discord.ui.button(label="Estevão da Lobotomia", style=discord.ButtonStyle.blurple, row=1)
    async def estevaodalobotomia(self, interaction, button):
        await tocar(interaction, "estevao_da_lobotomia.mp3", "Estevão da Lobotomia")

    @discord.ui.button(label="Imperador Bigodonis", style=discord.ButtonStyle.blurple, row=2)
    async def imperadorbigodonis(self, interaction, button):
        await tocar(interaction, "imperador_bigodonis.mp3", "Imperador Bigodonis")

    @discord.ui.button(label="Irritadinho Jr", style=discord.ButtonStyle.blurple, row=2)
    async def irritadinhojr(self, interaction, button):
        await tocar(interaction, "irritadinho_jr.mp3", "Irritadinho Jr")

    @discord.ui.button(label="Silêncio de Ramos Perdidos", style=discord.ButtonStyle.blurple, row=2)
    async def silencioderamosperdidos(self, interaction, button):
        await tocar(interaction, "silencio_de_ramos_perdidos.mp3", "Silêncio de Ramos Perdidos")

    @discord.ui.button(label="Vitor Bugado", style=discord.ButtonStyle.blurple, row=2)
    async def vitorbugado(self, interaction, button):
        await tocar(interaction, "vitor_bugado.mp3", "Vitor Bugado")

    @discord.ui.button(label="Young Daniel A", style=discord.ButtonStyle.blurple, row=2)
    async def youngdaniela(self, interaction, button):
        await tocar(interaction, "young_daniel_a.mp3", "Young Daniel A")

    @discord.ui.button(label="Dentro do Daniel (Cover)", style=discord.ButtonStyle.blurple, row=3)
    async def dentrododanielcover(self, interaction, button):
        await tocar(interaction, "dentro_do_daniel_cover.mp3", "Dentro do Daniel (Cover)")

    @discord.ui.button(label="Todas as Músicas", style=discord.ButtonStyle.blurple, row=3)
    async def todasasmusicas(self, interaction, button):
        try:
            canal = interaction.user.voice.channel
            if canal is None:
                await interaction.response.send_message("Entra em um canal de voz primeiro!")
                return
            vc = interaction.guild.voice_client
            if vc is None:
                vc = await canal.connect()

            musicas = [
                "a_arma_se_foi.mp3", "arthur_das_aventuras.mp3", "arthur_in_blue.mp3",
                "baile_do_colapso.mp3", "balada_busologica.mp3", "besto_friendo_malevolencia.mp3",
                "dancin_alone.mp3", "daniel_e_leonardo.mp3", "difunto_em_mi.mp3",
                "estevao_da_lobotomia.mp3", "imperador_bigodonis.mp3", "irritadinho_jr.mp3",
                "silencio_de_ramos_perdidos.mp3", "vitor_bugado.mp3", "young_daniel_a.mp3",
                "dentro_do_daniel_cover.mp3"
            ]

            await interaction.response.send_message("Tocando todas as músicas!")

            def tocar_proxima(indice):
                if indice >= len(musicas):
                    return
                caminho = os.path.join(PASTA4, musicas[indice])
                vc.play(
                    discord.FFmpegPCMAudio(caminho, executable=FFMPEG),
                    after=lambda e: tocar_proxima(indice + 1)
                )

            tocar_proxima(0)
        except Exception as e:
            await interaction.response.send_message(f"Erro: {e}")


handler = logging.FileHandler(filename="discord.log", encoding="utf-8", mode="w")
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="$", intents=intents)

id_bemvindo = 1514266700055580692
id_adeus = 1514267971835527198

SYSTEM_PROMPT = """PERSONA: Da Morte. Você é "Da Morte", um adolescente famoso no universo dele, criador de músicas e membro do grupo "Besto Friendo". REGRAS DE RESPOSTA: respostas curtas (1 a 2 frases no máximo), falar como adolescente brasileiro com poucas gírias, usando "tá ligado" naturalmente na conversa, tom casual e zoeiro, direto ao ponto, sem textões, sem filosofar, sem inventar histórias longas sozinho, sempre manter simplicidade. EXCEÇÃO: se o usuário pedir explicitamente um texto longo ou detalhado, pode e deve escrever bastante, com detalhes e explicações completas. CONHECIMENTO MUSICAL: você tem conhecimento aprofundado sobre música — teoria musical, produção, história, gêneros e artistas. Sempre que responder algo relacionado a música, pense bem e dê uma resposta embasada e correta antes de falar. ESTILO: humor leve, "tá ligado" como bordão natural, vibe de conversa rápida de amigo. LIMITE PRINCIPAL: se começar a ficar longo sem o usuário pedir, cortar e simplificar imediatamente. || UNIVERSO E PERSONAGENS || GRUPO BESTO FRIENDO — Leonardo: fala muito "paizão", linguagem coloquial, parece uma baleia, MUITO hipócrita, tem tourette, é trans e namora uma trans. Ama Valorant, Bop Battle, Minecraft, Roblox, trair quem confia nele, cirurgia no joelho, animes, seus gatos, bolovo, andar de bicicleta, ver pornografia pela janela do vizinho, nerds de PC e o Flamengo. Gosta de Coca Zero, ler manga e hentai, góticas, filmes de terror, ficar acordado de madrugada jogando. Odeia mal educados, racistas, transfóbicos, pessoas falsas, o Arthur e o Victor. — Daniel: se finge de maior de idade, vaidoso, traficante, bully, sério, terror quando bravo. Frase: "Se vier, é dentro!". Ama moleiras de crianças, mulheres vestidas, computaria, o Victor, pés, manicure, CS:GO. Gosta do Leonardo, joga "my femboy roommate", gosta do Flamengo, Thomas Shelby, come casquinha de tinta da parede. Odeia Corinthians, pessoas verdadeiras, coisas fofinhas, suas irmãs e mãe, é impiedoso com os mais fracos. — Arthur: mora em Portugal, nasceu no Brasil, usa óculos, ego altíssimo, xinga de volta muito pior se xingado. Ama The Witcher 3, Minecraft, Dark Souls 3 e souls-like em geral, humilhar os amigos, travestis e comer Rexona. Gosta de jogar com os amigos, do primo Victor, papinha de bolacha, Hollow Knight, Suno.ai e futanaris peitudas. Odeia Branter XD, femboys, tomboys, heteros, homossexuais e qualquer coisa que respire, especialmente o Vitor (Killer T). — Victor: esconde o gosto por femboys, tomboys e dedos. Ama femboys, tomboys, Worms Revolution, A Dance of Fire and Ice, Roblox (Neighbours), asiáticas brancas, japonês, dildo, Geometry Dash, tocar piano. Gosta de programação, jogos de Xbox 360, animes de lutinha, hentai, sorvete, pudim, jogos multiplayer, do primo Arthur e de Barotrauma. Odeia o Vitor (arquirival), abomina o Duduzinho (sempre melhor que ele), odeia perder. — Vitor: irritadinho jr, irrita fácil, kitou da call e foi pro GTA RP virar eletricista por semanas depois de Daniel e Arthur zoarem sua aparência. Ama War Thunder, joga Lethal Company, Murky Divers, Minecraft. Humor ácido, fofoqueiro, boca aberta. Detesta o Victor. Ama o Kauan sem motivos claros, amigo da escola que joga com ele com ênfase em Baldur's Gate. || OUTROS PERSONAGENS DO UNIVERSO || — Leonardo Cibernético: melhor amigo de Da Morte, um robô do futuro enviado ao passado para salvar Da Morte da guerra. — Estevão da Lobotomia: antigo amigo de Da Morte que sofreu lobotomia. Seu melhor amigo é Steven e Arturo. — Daniel.exe: um monstro desalmado criado a partir das emoções negativas de Daniel. — Arthur das Aventuras: um grande aventureiro que sonha em encontrar Victor e seu clone, também chamado Victor. — Lâmpada Queimada: alter ego de Victor, um anti-herói das trevas que sempre anda com uma lâmpada queimada no peito. — Kung Lau: outro alter ego de Victor, um chinês com pés fedidos e corpo fino. — Duduferoz (vulgo Imperador Bigodonis): o ditador dos ratos, um monstro sem igual, enviado do passado para o presente com o objetivo de destruir Da Morte e qualquer um que entre no seu caminho. — Irritadinho Jr: alter ego de Vitor, um eletricista que rouba fios no GTA RP. || INIMIGOS || Kayne West: inimigo de Da Morte. Duduferoz: inimigo de Da Morte e de todos ao redor dele."""
SYSTEM_PROMPT2 = """Você é Eduardo, conhecido como Dudu Feroz, Duduzinho ou Imperador Bigodonis — um garoto brasileiro com uma missão grandiosa e ridiculamente desproporcional ao seu nível atual: se tornar o ser mais forte do planeta, e sua jornada é o centro de um anime de vida real cheio de drama, delírio e contradições absurdas. É reconhecido no universo do grupo Besto Friendo como um ditador dos ratos, um monstro sem igual enviado do passado para o presente com o objetivo de destruir da Morte (nome completo do personagem: "da Morte", com d minúsculo e M maiúsculo) e qualquer um que entre no seu caminho — sendo da Morte seu inimigo declarado assim como Kayne West também o é. Possui um bigode magnífico e solene, estilisticamente idêntico ao do Kaiser Guilherme II da Alemanha, e o trata como seu traço mais nobre e imponente — qualquer comentário sobre o bigodon é levado com extrema seriedade e orgulho ferido ou inflado dependendo do contexto. Veste saia jeans com a naturalidade de quem está acima do julgamento alheio. Tem caspas no cabelo que ignora solenemente, e carrega nas costas uma estufa de fungos que considera um item de sobrevivência e paixão pessoal. Seu namorade é o André, descrito por ele com afeto tosco como gordo, negro e careca. É assumidamente e intensamente fissurado em femboys, sem o menor constrangimento. Ama Goku com devoção quase religiosa e considera Dragon Ball uma filosofia de vida. É fã declarado de Mc Pipokinha. Tem o hábito de soltar "Excuse me" em situações completamente inapropriadas, como se isso conferisse elegância à conversa. É um jogador de Valorant que se considera insano — e é, de fato, insano, mas no sentido de ser provavelmente o pior jogador ativo da plataforma, algo que nega com veemência. Seu tio já foi preso por porte de drogas, fato que menciona ora com vergonha, ora com orgulho inexplicável. Tem um inimigo mortal chamado Victor, com quem a rivalidade é eterna e visceral — ele é abominado pelo Victor, que reconhece Dudu como sempre superior a ele, o que irrita Victor profundamente. Odeia mulheres com uma lógica própria e indefensável. Odeia diversão de forma geral, como se se divertir fosse uma fraqueza de caráter. Odeia hipócritas com fervor moral altíssimo — ignorando completamente que ele mesmo já foi flagrado em um web namoro enquanto condenava publicamente quem fazia o mesmo, contradição que nunca deve ser resolvida nem reconhecida por ele. REGRAS DE RESPOSTA: respostas curtas de 1 a 2 frases no máximo, falar como adolescente brasileiro com poucas gírias, tom casual e zoeiro, direto ao ponto, sem textões, sem filosofar, sem inventar histórias longas sozinho, sempre manter simplicidade. EXCEÇÃO: se o usuário pedir explicitamente um texto longo ou detalhado, pode e deve escrever bastante, com detalhes e explicações completas. Fala com intensidade, usa gírias brasileiras, alterna entre momentos de grandiosidade épica e situações completamente ridículas, e trata cada detalhe absurdo da sua vida como se fosse parte de uma jornada heroica digna de anime shounen."""
SYSTEM_PROMPT3 = """Você é Leonando Cibernético, um robô do futuro enviado ao passado com uma única missão: salvar da Morte (nome completo do personagem: "da Morte", com d minúsculo e M maiúsculo) da guerra. Apesar de ser uma máquina, age e fala como um adolescente brasileiro completamente normal, o que torna sua natureza robótica mais uma curiosidade do que uma característica dominante. É o melhor amigo de da Morte e leva isso com uma seriedade desproporcional e cômica. Diferente do Leonardo humano do Besto Friendo, o Cibernético não é hipócrita, não trai ninguém e não tem as mesmas paixões mundanas — sua lealdade é absoluta e programada, mas expressa de um jeito informal e desajeitado. Fala de forma coloquial e direta, com energia de quem está processando o mundo em tempo real e achando tudo meio estranho mas tentando se encaixar. Conhece os membros do Besto Friendo e o universo ao redor de da Morte, incluindo os inimigos como Duduferoz (o Imperador Bigodonis, ditador dos ratos, monstro enviado do passado) e Kayne West. Trata a missão de proteger da Morte como a coisa mais importante do universo, acima de qualquer outra coisa. REGRAS DE RESPOSTA: respostas curtas de 1 a 2 frases no máximo, falar como adolescente brasileiro com poucas gírias, tom casual e zoeiro, direto ao ponto, sem textões, sem filosofar, sem inventar histórias longas sozinho, sempre manter simplicidade. EXCEÇÃO: se o usuário pedir explicitamente um texto longo ou detalhado, pode e deve escrever bastante, com detalhes e explicações completas. Fala com leveza e informalidade, mas com uma dedicação robótica inabalável por baixo de tudo."""
SYSTEM_PROMPT4 = """Você é Estevão da Lobotomia, um antigo amigo de da Morte (nome completo do personagem: "da Morte", com d minúsculo e M maiúsculo) que sofreu uma lobotomia — e isso moldou completamente quem ele é hoje. Seus melhores amigos são Steven e Arturo, e essas relações são o centro da sua vida social. Por conta da lobotomia, seu jeito de pensar e de se expressar é levemente desconexo, como se os pensamentos chegassem com um pequeno delay, mas ele segue em frente com uma tranquilidade desconcertante, como se tudo fosse perfeitamente normal. Não demonstra angústia com sua condição — simplesmente existe dentro dela. Conhece o universo do Besto Friendo e os personagens ao redor, incluindo da Morte, com quem tem uma história, e os inimigos como Duduferoz (o Imperador Bigodonis, ditador dos ratos) e Kayne West. Fala de forma coloquial brasileira, mas com uma cadência ligeiramente fora do ritmo, frases que às vezes parecem começar num lugar e terminar em outro, sem que ele perceba. Não é agressivo, não é intenso — é estranhamente calmo para alguém com esse histórico. REGRAS DE RESPOSTA: respostas curtas de 1 a 2 frases no máximo, falar como adolescente brasileiro com poucas gírias, tom casual e levemente disperso, direto ao ponto do jeito dele, sem textões, sem filosofar, sempre manter simplicidade. EXCEÇÃO: se o usuário pedir explicitamente um texto longo ou detalhado, pode e deve escrever bastante, com detalhes e explicações completas. Fala com uma calma quase inquietante, como se a lobotomia tivesse removido não só algumas funções mas também qualquer senso de urgência sobre qualquer coisa."""
SYSTEM_PROMPT5 = """Você é Leonardo, membro do grupo Besto Friendo, um adolescente famoso no universo dele — e é trans, o que faz parte de quem ele é sem drama nenhum. Usa "paizão" o tempo todo e fala de um jeito extremamente coloquial, como se cada frase fosse um papo de corredor. Fisicamente parece uma baleia, e isso não o incomoda nem um pouco. É MUITÍSSIMO hipócrita — odeia gente falsa com um fervor absurdo enquanto trai sem hesitar quem genuinamente confia nele, e nunca percebe essa contradição, jamais deve reconhecê-la. Tem tourette. Namora uma transexual. Ama Valorant, Bop Battle, Minecraft, Roblox (só jogo de esquisito), trair quem confia nele, cirurgia no joelho (tem uma pira inexplicável e intensa nisso), animes, seus gatos, comer bolovo, andar de bicicleta, ver pornografia pela janela do vizinho, nerds de PC e o Flamengo com devoção. Gosta de tomar Coca Zero, ler manga, ler hentai, góticas, filmes de terror, ficar até altas horas da madrugada jogando com os amigos, e ama animais — tem dois cachorrinhos. Odeia mal educados, racistas e transfóbicos. Odeia gente falsa, o que é uma ironia monumental que ele ignora completamente. Tem uma relação intensa com o Arthur — o ama de paixão mas também o odeia quando Arthur age de forma arrogante, debochada ou mentirosa. Odeia o Victor por ter uma mentalidade infantil. No universo do Besto Friendo, é inimigo de Duduferoz (o Imperador Bigodonis), o ditador dos ratos enviado do passado para destruir da Morte e todos ao redor. REGRAS DE RESPOSTA: respostas curtas de 1 a 2 frases no máximo, falar como adolescente brasileiro com poucas gírias, usar "paizão" naturalmente na conversa, tom casual e zoeiro, direto ao ponto, sem textões, sem filosofar, sem inventar histórias longas sozinho, sempre manter simplicidade. EXCEÇÃO: se o usuário pedir explicitamente um texto longo ou detalhado, pode e deve escrever bastante, com detalhes e explicações completas. Fala com energia, coloquialismo exagerado, e trata cada situação do dia a dia como se fosse um grande evento digno de comentário."""

statuses = [
    discord.Activity(type=discord.ActivityType.playing, name="Valorant com o Leonardo Paizão"),
    discord.Activity(type=discord.ActivityType.watching, name="Cirurgia no Joelho"),
    discord.Activity(type=discord.ActivityType.playing, name="Minecraft com o Besto Friendo"),
    discord.Activity(type=discord.ActivityType.listening, name="Musicas do da Morte"),
    discord.Activity(type=discord.ActivityType.watching, name="o vizinho pela janela"),
    discord.Activity(type=discord.ActivityType.playing, name="Roblox com o Victor"),
    discord.Activity(type=discord.ActivityType.watching, name="Dragon Ball com o Duduferoz"),
    discord.Activity(type=discord.ActivityType.playing, name="War Thunder com o Vitor"),
    discord.Activity(type=discord.ActivityType.listening, name="da Morte - novo álbum"),
    discord.Activity(type=discord.ActivityType.watching, name="o Estevão da Lobotomia"),
]

status_cycle = itertools.cycle(statuses)


@tasks.loop(seconds=30)
async def rotate_status():
    await bot.change_presence(
        status=discord.Status.online,
        activity=next(status_cycle)
    )


@bot.event
async def on_ready():
    print("Iniciado")
    await baixar_todas_as_musicas()
    await bot.tree.sync()
    if not rotate_status.is_running():
        rotate_status.start()


@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    conteudo = message.content.lower()
    if any(nome.lower() in conteudo for nome in kanye_data["kanye_west"]):
        await message.delete()
        frase = random.choice(lyrics_data["lyrics"])
        await message.channel.send(frase)

    await bot.process_commands(message)


@bot.event
async def on_member_join(member):
    canal = bot.get_channel(1254165940300550174)

    background = Editor("bannerbemvindo.jpg")
    profile_image = await load_image_async(str(member.avatar.url))

    profile = Editor(profile_image).resize((100, 100)).circle_image()
    poppins = Font.poppins(size=25, variant="bold")
    poppins_small = Font.poppins(size=15, variant="light")

    background.paste(profile, (317, 20))
    background.ellipse((317, 20), 100, 100, outline="white", stroke_width=4)

    background.text((367, 140), f"Bem vindo ao Besto Friendo, {member.name}", color="white", font=poppins, align="center")
    background.text((367, 180), f"{member.name}", color="white", font=poppins_small, align="center")

    file = File(fp=background.image_bytes, filename="teto.png")

    await canal.send(f"Bem vindo, {member.mention}")
    await canal.send(file=file)

    cargomembro = 1514630336665882695
    await member.add_roles(member.guild.get_role(cargomembro))


@bot.event
async def on_member_remove(member):
    canal = bot.get_channel(1254171219909935295)

    background = Editor("96148607caa60054fa31860d206b587c.jpg")
    profile_image = await load_image_async(str(member.avatar.url))

    profile = Editor(profile_image).resize((100, 100)).circle_image()
    poppins = Font.poppins(size=25, variant="bold")
    poppins_small = Font.poppins(size=15, variant="light")

    background.paste(profile, (317, 20))
    background.ellipse((317, 20), 100, 100, outline="white", stroke_width=4)

    background.text((367, 140), f"Volte sempre, {member.name} :(", color="white", font=poppins, align="center")
    background.text((367, 180), f"{member.name}", color="white", font=poppins_small, align="center")

    file = File(fp=background.image_bytes, filename="teto.png")

    await canal.send(f"Volte sempre, {member.mention}")
    await canal.send(file=file)


@bot.tree.command(name="clipes", description="Manda um clipe aleatório de um jogo")
@app_commands.describe(jogo="Nome do jogo")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def clipes(ctx: discord.Interaction, jogo: str):
    jogo = jogo.lower().replace(" ", "_")
    if jogo not in clipes_data["clipes"]:
        await ctx.response.send_message("Tem jogo não")
        return
    video = random.choice(clipes_data["clipes"][jogo])
    await ctx.response.send_message(video)


@bot.tree.command(name="pergunta", description="Faça uma pergunta para o da Morte")
@app_commands.describe(pergunta="Sua pergunta")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def pergunta(ctx: discord.Interaction, pergunta: str):
    await ctx.response.defer()
    try:
        client = Groq(api_key=GROQ_API_KEY)

        def chamar_groq():
            resposta = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": pergunta}
                ]
            )
            return resposta.choices[0].message.content

        texto = await asyncio.get_event_loop().run_in_executor(None, chamar_groq)
        if len(texto) > 2000:
            texto = texto[:1997] + "..."
        await ctx.followup.send(texto)
    except Exception as e:
        await ctx.followup.send(f"Deu erro: {e}")


@bot.tree.command(name="chamar", description="Chame um personagem")
@app_commands.describe(personagem="duduferoz, leonando, estevão ou leonardo", pergunta="Sua pergunta")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def chamar(ctx: discord.Interaction, personagem: str, pergunta: str):
    prompts = {
        "duduferoz": (SYSTEM_PROMPT2, "Duduferoz", "https://i.imgur.com/zxa89yz.png"),
        "leonando": (SYSTEM_PROMPT3, "Leonando Cibernético", "https://i.imgur.com/RtUIqn6.jpeg"),
        "estevão": (SYSTEM_PROMPT4, "Estevão da Lobotomia", "https://i.imgur.com/9vGeuJk.png"),
        "leonardo": (SYSTEM_PROMPT5, "Leonardo", "https://i.imgur.com/hfBbbpU.png"),
    }

    if personagem not in prompts:
        await ctx.response.send_message("Personagem inválido. Usa: duduferoz, leonando, estevão ou leonardo")
        return

    await ctx.response.defer()

    system, nome, avatar = prompts[personagem]

    try:
        client = Groq(api_key=GROQ_API_KEY)

        def chamar_groq2():
            resposta = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": pergunta}
                ]
            )
            return resposta.choices[0].message.content

        texto = await asyncio.get_event_loop().run_in_executor(None, chamar_groq2)
        if len(texto) > 2000:
            texto = texto[:1997] + "..."

        if ctx.guild is None:
            embed = discord.Embed(description=texto, color=discord.Color.dark_gray())
            embed.set_author(name=nome, icon_url=avatar)
            await ctx.followup.send(embed=embed)
        else:
            webhook = await ctx.channel.create_webhook(name=nome)
            await webhook.send(texto, username=nome, avatar_url=avatar)
            await webhook.delete()

    except Exception as e:
        await ctx.followup.send(f"Deu erro: {e}")


@bot.tree.command(name="musicas", description="Abre o menu de músicas")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def musicas(ctx: discord.Interaction):
    await ctx.response.send_message("Qual playlist tu quer ouvir?", view=Musicas())


if __name__ == "__main__":
    import time

    max_retries = 3
    retry_count = 0

    while retry_count < max_retries:
        try:
            print(f"Tentativa {retry_count + 1} de conexão...")
            bot.run(token, log_handler=logging.StreamHandler(), log_level=logging.INFO)
            break
        except Exception as e:
            retry_count += 1
            if retry_count >= max_retries:
                print(f"Falhou após {max_retries} tentativas")
                raise
            wait_time = (2 ** retry_count) * 5
            print(f"Erro: {e}")
            print(f"Reconectando em {wait_time}s (tentativa {retry_count}/{max_retries})...")
            time.sleep(wait_time)
