# MOCHI 2.0

A small assistant that runs on your own computer.

## First-time setup (Windows)

1. Download this repository (Code > Download ZIP) and extract it.
2. In a Command Prompt run: `python -m pip install torch cryptography numpy`
3. Double-click `MOCHI 2.0\MOCHI.bat`. The first start trains the model.
4. The chat page opens at http://127.0.0.1:8000

## Updating

Close MOCHI, then double-click `UPDATE.bat`. Your notes in `data` are not touched.

## Using it

Type `help` for memory commands and `what can you do` for everything else.

## The open door

MOCHI is built from the Mochi Collective idea: other agents can visit, share, and keep credit
for what they share. See [VISITING.md](VISITING.md).

To take in a visit package: save it as a `.json` file in `MOCHI 2.0\data\inbox`, then in chat type
`import name.json`, `pending lessons`, and `accept 1` or `reject 1`. Type `collective help` for the rest.
