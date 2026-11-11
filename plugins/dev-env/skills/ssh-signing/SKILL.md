---
name: ssh-signing
description: Przeprowadź użytkownika krok po kroku przez przejście z podpisywania commitów GPG na podpisywanie kluczem SSH (WSL + zsh + GitLab), łącznie z trwałym ssh-agentem i testem podpisu. Uruchamiany ręcznie jako /dev-env:ssh-signing, gdy podpis commitów nie działa ("gpg failed to sign", "ssh signing").
disable-model-invocation: true
---

# Podpisywanie commitów kluczem SSH

Prowadzisz użytkownika interaktywnie. Po każdym kroku krótko mówisz, co zrobiłeś i co dalej. Zanim zmienisz plik konfiguracyjny (`~/.zshrc`, `~/.ssh/config`, `~/.gitconfig`), pokazujesz dokładnie, co dopiszesz lub zmienisz, i czekasz na zgodę. Nie dotykasz żadnego repozytorium projektu: testy robisz w osobnym, tymczasowym repo w katalogu scratchpad.

## Stan wyjściowy z pierwszej migracji w WSL (2026-10-29; to tylko punkt odniesienia, zawsze zweryfikuj w kroku 1)

- WSL2, powłoka zsh. `GPG_TTY` ustawione tylko w `~/.bashrc`, więc w zsh podpis GPG kończy się błędem `Inappropriate ioctl for device`.
- `~/.gitconfig`: `commit.gpgsign true`, `gpg.format openpgp`, `user.signingkey 9C9E92E924AC08C9` (klucz GPG).
- Klucz SSH: `~/.ssh/id_ed25519_gitlab`, prawdopodobnie z hasłem. Używany do `git@gitlab.com`.
- ssh-agent nie działa (`SSH_AUTH_SOCK` puste).

## Kroki

1. **Diagnoza.** Sprawdź: `ls ~/.ssh`, `cat ~/.ssh/config`, `ssh-add -l`, `git config --global --get-regexp '^(user|commit|gpg|tag)\.'`, `ssh -T git@gitlab.com`. Podsumuj w 2–3 zdaniach.

2. **Wybór klucza.** Zaproponuj ponowne użycie `id_ed25519_gitlab` (jeden klucz do logowania i podpisów to w GitLabie normalna praktyka). Osobny klucz tylko do podpisów to opcja dla bardziej ostrożnych. Zapytaj użytkownika.

3. **Trwały ssh-agent.** Bez agenta każdy podpis pyta o hasło w terminalu i znowu psuje commity z GUI/agenta. Zaproponuj dopisanie do `~/.zshrc`:

   ```zsh
   # ssh-agent ze stałym gniazdem, współdzielony przez wszystkie powłoki w WSL
   export SSH_AUTH_SOCK="$HOME/.ssh/agent.sock"
   ssh-add -l >/dev/null 2>&1
   if [ $? -eq 2 ]; then
     rm -f "$SSH_AUTH_SOCK"
     ssh-agent -a "$SSH_AUTH_SOCK" >/dev/null
   fi
   ```

   oraz `AddKeysToAgent yes` w `~/.ssh/config` (w bloku `Host gitlab.com` albo `Host *`). Hasło klucza użytkownik wpisuje sam, w swoim terminalu: `ssh-add ~/.ssh/id_ed25519_gitlab`. Nie wpisuj hasła za niego i nie proś o nie. Wyjaśnij, że agent żyje do restartu WSL (`wsl --shutdown` lub restart Windows), potem trzeba raz ponownie wykonać `ssh-add`.

4. **Konfiguracja gita** (globalnie, po zgodzie):

   ```bash
   git config --global gpg.format ssh
   git config --global user.signingkey ~/.ssh/id_ed25519_gitlab.pub
   git config --global commit.gpgsign true
   git config --global gpg.ssh.allowedSignersFile ~/.ssh/allowed_signers
   ```

   Utwórz `~/.ssh/allowed_signers` z linią `<user.email> namespaces="git" <zawartość .pub>`. Służy tylko do lokalnej weryfikacji (`git log --show-signature`).

5. **GitLab (robi użytkownik w przeglądarce).** User Settings → SSH Keys → przy kluczu ustawić *Usage type* na **Authentication & Signing** (albo dodać ten sam klucz ponownie z typem Signing). Klucza GPG z GitLaba **nie usuwać**: dzięki niemu stare commity dalej mają status Verified.

6. **Test.** W tymczasowym katalogu w scratchpadzie: `git init`, `git commit --allow-empty -m "ssh signing test"`, `git log --show-signature -1`. Oczekiwane: `Good "git" signature for <email>`. Uruchom to z własnej powłoki (bez TTY), żeby potwierdzić, że podpis działa też poza interaktywnym terminalem. Potem usuń tymczasowe repo.

7. **Sprzątanie (opcjonalne, zapytaj).** Wpisy `GPG_TTY` w `~/.bashrc` i `gpg-agent.conf` można zostawić, nie przeszkadzają. Klucz GPG zostaje w keyringu do weryfikacji starych commitów.

8. **Podsumowanie.** Co zmieniono (pliki + komendy), co użytkownik musi pamiętać (`ssh-add` po restarcie WSL), i że commity na GitLabie po pierwszym pushu powinny mieć plakietkę Verified.
