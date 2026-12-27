# Guia Rápido do Leitor Virtual

Bem-vindo ao **Leitor Virtual**, um leitor de texto para voz desenvolvido especialmente para arquivos **Markdown** com síntese **100% offline** e foco em conforto visual.

Este documento de exemplo reúne os principais elementos de Markdown para você testar a limpeza automática de sintaxe, a entonação natural em português e a navegação por parágrafos.

## Por que usar este leitor?

Quando trabalhamos com textos longos gerados por inteligência artificial no Bloco de Notas, a leitura contínua na tela cansa rapidamente a visão. Com o Leitor Virtual, você pode ouvir o conteúdo com pausas naturais e acompanhar o parágrafo destacado sem esforço.

> A boa acessibilidade começa quando a ferramenta se adapta ao ritmo dos seus olhos e da sua atenção.

## Recursos principais

- **Vozes neurais offline**: funciona sem internet usando o motor Kokoro-ONNX.
- **Monitoramento ao vivo**: salve o arquivo no Bloco de Notas e a interface atualiza automaticamente.
- **Limpeza de sintaxe**: links como [Documentação do Markdown](https://www.markdownguide.org) são lidos apenas pelo rótulo, sem soletrar endereços da web.
- **Exportação de áudio**: salve a leitura completa em WAV ou MP3 para ouvir onde preferir.
- [x] Tema escuro confortável para reduzir o cansaço visual
- [ ] Adicionar seus próprios arquivos Markdown para testar

## Exemplo de bloco de código

O bloco abaixo deve aparecer recolhido na tela e ser pulado na leitura com apenas um aviso breve:

```python
def saudar(nome: str) -> str:
    return f"Olá, {nome}! Este código não será soletrado pelo leitor."

print(saudar("Mundo"))
```

Continuando a leitura logo depois do código: URLs soltas como https://exemplo.com/pagina/muito/longa?param=123 também são ignoradas pela voz para manter a escuta fluida.

![Ilustração de ondas sonoras suaves](https://exemplo.com/imagem.png)

## Resumo de atalhos e controles

| Atalho | Ação | Descrição |
| --- | --- | --- |
| Espaço | Play ou Pause | Inicia ou pausa a leitura do parágrafo atual |
| Seta Direita | Próximo | Avança imediatamente para o próximo parágrafo |
| Seta Esquerda | Anterior | Volta para o parágrafo anterior |
| Setas Cima/Baixo | Velocidade | Ajusta a velocidade entre 0.75x e 2.0x |

## Conclusão

Agora você pode experimentar vincular um arquivo `.md` do seu computador, alterar uma frase no Bloco de Notas, pressionar Ctrl+S e ver o Leitor Virtual atualizar o texto ao vivo!
