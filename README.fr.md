<div align="center">

# rocq-ledger

**Français** · [English](README.md)

**Ne recompiler que ce qu'une modification Rocq touche vraiment.**<br/>
Fichiers `.vo` périmés, coûts de build, chemins de chargement et builds incrémentaux à arrêt anticipé.

[![CI](https://github.com/aizelin/rocq-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/aizelin/rocq-ledger/actions/workflows/ci.yml)
[![Version](https://img.shields.io/github/v/release/aizelin/rocq-ledger?color=283272)](https://github.com/aizelin/rocq-ledger/releases)
[![Licence : Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-283272)](pyproject.toml)
![Dépendances Python : aucune](https://img.shields.io/badge/d%C3%A9pendances%20Python-aucune-2e7d32)

[En bref](#en-bref) · [Installation](#installation) · [Démarrage rapide](#démarrage-rapide) · [Commandes](#commandes) · [Tests](#tests) · [Contribuer](#contribuer)

</div>

---

## En bref

`rocq-ledger` tient les comptes des builds [Rocq](https://rocq-prover.org) (Coq). Il ne produit jamais de preuve : il
décide ce qu'il faut recompiler et dit ce qu'un build a coûté.

| Commande | Ce qu'elle donne |
|---|---|
| `fresh` | les fichiers `.vo` périmés ou incohérents avec leurs sources et leurs dépendances |
| `cost` | la durée de compilation par module, les dépendants, le chemin critique et le coût moyen d'une modification |
| `build` | un build incrémental qui saute les dépendants d'un module dont l'interface n'a pas changé (arrêt anticipé) |
| `env` | les options `-Q`, un `_CoqProject` ou une variable shell, à partir d'un seul fichier TOML à profils |

<p align="center">
  <img alt="Après une modification de A.v, rocq-ledger recompile A et compare son empreinte d'interface : inchangée, les modules qui en dépendent sont épargnés, sinon ils sont recompilés ; c'est testé, pas prouvé" src="docs/img/how-it-works.fr.svg" width="640">
</p>

Toute modification de preuve ne garde pas l'empreinte : si elle décale la position d'une déclaration suivante,
l'empreinte change. Voir [docs/early-cutoff.md](docs/early-cutoff.md) (en anglais).

## Prérequis

- Python 3.9 ou plus récent ; la commande `env` demande Python 3.11 ou plus récent (`tomllib`).
- Rocq (la commande `rocq` ; testé avec Rocq 9.2) pour `c` et `build`. `fresh`, `cost`, `env` et `digest` ne font que
  lire des fichiers.

## Installation

```sh
pipx install git+https://github.com/aizelin/rocq-ledger@v0.1.0
# ou, dans un environnement virtuel :
python -m pip install git+https://github.com/aizelin/rocq-ledger@v0.1.0
```

Cela installe la commande `rocq-ledger`. L'outil s'utilise aussi sans installation :
`python3 -I rocq_ledger.py ...`.

## Démarrage rapide

Une chaîne `A <- B <- C`, compilée une fois, puis la modification d'un corps de preuve dans `A` :

```console
$ rocq-ledger build demo
BUILD A  [no .vo]
BUILD B  [no .vo]
BUILD C  [no .vo]
built 3, up to date 0, failed 0; interface unchanged after rebuild (dependents spared): 0

$ sed -i 's/Proof. reflexivity. Qed./Proof. unfold a. reflexivity. Qed./' demo/A.v
$ rocq-ledger fresh demo
demo: 3 .v, 3 .vo  (checked by registry: 3)
  inconsistent (would fail to load): 0
  source changed since build: 1
    A  (source hash differs from the one recorded at build time)
  outdated through a dependency: 2
    B  <- A
    C  <- A
  no .vo yet: 0   .vo without .v: 0

$ rocq-ledger build demo
BUILD A  [source changed]
built 1, up to date 2, failed 0; interface unchanged after rebuild (dependents spared): 1 [A]
```

`A` a été recompilé ; l'empreinte de son interface n'a pas changé, donc `B` et `C` sont restés tels quels.
`rocq-ledger cost demo` donne ensuite le chemin critique et les modules dont la recompilation coûte le plus, sur toutes
les modifications possibles.

## Commandes

| Commande | Rôle |
|---|---|
| `fresh DIR` | liste les `.vo` périmés ou incohérents avec leurs sources et dépendances (empreintes du registre ; à défaut, dates des fichiers) |
| `cost DIR` | durée de compilation par module (journaux, sortie de `-time-file` ou registre), dépendants, chemin critique, coût moyen d'une modification |
| `env PROFILE` | produit les options `-Q`, un `_CoqProject` ou une variable shell à partir d'un fichier TOML avec profils, `extends` et `${vars}` |
| `c FLAGS... F.v` | lance `rocq c` sur un fichier et note le résultat dans le registre |
| `build DIR` | build incrémental à arrêt anticipé sur l'empreinte d'interface (`--rocq` accepte un script intermédiaire ; `--flags`, `--only`, `-n`, `--time`) |
| `digest F.vo` | affiche l'empreinte d'interface d'un `.vo` |

`rocq-ledger COMMANDE --help` donne les options de chaque commande. Les modules sont désignés par leur chemin relatif à
`DIR` (`--recursive` parcourt les sous-dossiers). Les dépendances viennent des commandes `Require` et
`From ... Require`, commentaires et chaînes retirés.

Code de retour : **0** succès ; **1** modules périmés trouvés (`fresh`), échec d'un module (`build`), ou code de `rocq`
(`c`) ; **2** erreur d'usage ou d'entrée.

### Le registre

Le registre `.rocq-ledger.json` se trouve dans le dossier du projet et contient, par module, le SHA-256 de la source, les
options, la version de Rocq, les empreintes de toutes les dépendances transitives et la durée de compilation. Sans
registre, `fresh` se rabat sur les dates des fichiers.

### Arrêt anticipé

Voir [docs/early-cutoff.md](docs/early-cutoff.md) (en anglais) : quelles modifications gardent l'empreinte, pourquoi
sauter les dépendants est sûr, et les limites. Les mesures se refont avec `experiments/early_cutoff.py`.

### Fichier d'environnement

```toml
[vars]
root = "~/work"

[profile.base]
paths = [{ dir = "${root}/lib", logical = "Lib" }]
args  = ["-w", "-notation-overridden"]

[profile.proofs]
extends = "base"
paths = [{ dir = ".", logical = "" }]
```

`rocq-ledger env proofs -c rocq-paths.toml` affiche `-Q ... -Q ... -w ...` ; `-f coqproject` et `-f sh` donnent les
autres formats ; `-D root=/other` remplace une variable.

## Tests

```sh
python -I tests/test_ledger.py
```

Ces tests utilisent un faux `rocq` qui écrit des `.vo` synthétiques au format documenté ; ils ne demandent pas Rocq.
`tests/test_real_rocq.py` rejoue le même scénario de `build` avec un vrai `rocq` s'il y en a un dans le `PATH`.
L'intégration continue lance les deux, le second dans le conteneur `rocq/rocq-prover:9.2`.

## Voir aussi

[rocq-buildspeed](https://github.com/aizelin/rocq-buildspeed) montre où passe le temps d'un build, et
[qed-bisect](https://github.com/aizelin/qed-bisect) trouve l'étape de preuve qui rend un `Qed` lent.

## Contribuer

Rapports de bogue, cas de test et correctifs sont les bienvenus, en français ou en anglais : voir
[CONTRIBUTING.md](CONTRIBUTING.md) et le [code de conduite](CODE_OF_CONDUCT.md). Les problèmes de sécurité se signalent
en privé, comme indiqué dans [SECURITY.md](SECURITY.md).

## Citation

Pour citer cet outil dans un travail universitaire, utilisez les métadonnées de [CITATION.cff](CITATION.cff).

## Licence

Sous [licence Apache 2.0](LICENSE). Voir [NOTICE](NOTICE).
