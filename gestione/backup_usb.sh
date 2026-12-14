#!/usr/bin/env bash
# backup_usb.sh - backup notturno dell'archivio sulla chiavetta USB (/mnt/usb, ext4).
#   - ogni notte una versione completa in /mnt/usb/backup/AAAA-MM-GG/:
#       METEO/       la cartella METEO del Pi senza DATI: il codice (SRC/, senza .git) e OLD/
#       METEO-dati/  i dati (sul Pi METEO/DATI), senza cio' che si rigenera o sta altrove (site/, radar_out/,
#                    history_out/, history_cache/, log, grezzi). Il nome resta quello di prima: cosi' ogni
#                    versione si collega alla precedente
#       crontab.txt  il blocco METEO del crontab
#   - i file uguali alla versione precedente sono hard link: occupano spazio una volta sola
#   - tiene le ultime KEEP versioni (30); ognuna contiene l'archivio intero, togliere la piu'
#     vecchia non cancella dati
#   - la nuova versione compare solo se la copia riesce; solo allora si tolgono le vecchie
# Protezioni:
#   - chiavetta non montata: esce senza scrivere (/mnt/usb sarebbe una cartella della SD)
#   - data non sincronizzata (il Pi non ha orologio interno): esce
#   - l'archivio (i file di */data-parsed/) scende sotto il 90% dei file della versione precedente:
#     scrive /mnt/usb/backup/.rotazione-ferma e non toglie piu'
#     versioni vecchie finche' qualcuno non controlla e cancella quel file
#   - copia parziale (rsync 23): la versione si salva, ma quella notte non si tolgono le vecchie
#   - mai due backup insieme (flock)
# Righe d'avviso nel log: 'ERRORE|ATTENZIONE: <etichetta> -- <dettagli>'. publish.sh porta solo
# l'etichetta nell'avviso GitHub 'Warning - backup off'.
#
# Uso:        ~/METEO/SRC/gestione/backup_usb.sh   (cron 04:40, vedi crontab_regioni.txt)
# Test:       BACKUP_MNT, BACKUP_DEST, BACKUP_METEO, BACKUP_DATI, BACKUP_KEEP, BACKUP_DAY
#             sostituiscono i valori qui sotto.
# Ripristino: cp -a / rsync -a da /mnt/usb/backup/<giorno>/
set -uo pipefail

CODE="$(cd "$(dirname "$0")/.." && pwd)"
MNT="${BACKUP_MNT:-/mnt/usb}"
DEST="${BACKUP_DEST:-$MNT/backup}"
SRC_CODE="${BACKUP_METEO:-$(dirname "$CODE")}"
SRC_DATA="${BACKUP_DATI:-${METEO_DATI:-$(dirname "$CODE")/DATI}}"
KEEP="${BACKUP_KEEP:-30}"
DAY="${BACKUP_DAY:-$(date +%F)}"
STOP="$DEST/.rotazione-ferma"

log() { echo "$(date '+%F %T') $*"; }
nfile() { find "$1" -type f 2>/dev/null | wc -l; }
# file d'archivio di una versione, per il controllo anti-cancellazione (prima del riordino i dati
# stavano in METEO/)
narch() { local d="$1/METEO-dati"; [ -d "$d" ] || d="$1/METEO"
          find "$d" -path '*/data-parsed/*' -type f 2>/dev/null | wc -l; }

exec 9>"$SRC_DATA/.backup.lock"
if ! flock -n 9; then
    log "un altro backup e' ancora in corso: salto"
    exit 0
fi
if ! mountpoint -q "$MNT"; then
    log "ERRORE: chiavetta assente -- $MNT non montata, backup saltato"
    exit 1
fi
if ! [[ $DAY =~ ^20[2-9][0-9]-[01][0-9]-[0-3][0-9]$ ]]; then
    log "ERRORE: orologio -- data '$DAY' non valida (non ancora sincronizzata?), backup saltato"
    exit 1
fi
if ! [[ $KEEP =~ ^[1-9][0-9]*$ ]]; then
    log "ERRORE: KEEP errato -- KEEP='$KEEP', serve un numero >= 1, backup saltato"
    exit 1
fi

mkdir -p "$DEST" || exit 1
WORK="$DEST/.in-corso"
rm -rf "$WORK"                     # resto di un run interrotto
mkdir -p "$WORK" || exit 1

# Versione precedente (anche quella di oggi, se e' un secondo run): i conteggi si leggono ora,
# perche' a fine run quella di oggi viene sostituita.
PREV=$(ls -1d "$DEST"/20??-??-?? 2>/dev/null | tail -1)
PREV_ARCH=""
[ -n "$PREV" ] && PREV_ARCH=$(narch "$PREV")
log "inizio versione $DAY${PREV:+ (file uguali collegati a ${PREV##*/})}"

NEWB=0          # byte copiati davvero (gli hard link non contano), per il log
PARTIAL=0
# copy <nome> <sorgente> [esclusioni rsync]. rsync 24 = file spariti durante la copia (compressi dal
# gzip notturno): la copia vale. 23 = qualche file non copiato: versione parziale.
copy() {
    local name=$1 src=$2 rc b
    shift 2
    if [ ! -d "$src" ]; then
        log "ATTENZIONE: $name mancante -- $src non esiste, non salvato"
        return
    fi
    local link=() prev="$PREV/$name"
    [ "$name" = METEO-dati ] && [ ! -d "$prev" ] && prev="$PREV/METEO"      # versione di prima del riordino
    [ -n "$PREV" ] && [ -d "$prev" ] && link=(--link-dest="$prev")
    rsync -a --stats "${link[@]}" "$@" "$src/" "$WORK/$name/" > "$DEST/.stats"
    rc=$?
    if [ $rc -eq 23 ]; then
        PARTIAL=1
        log "ATTENZIONE: copia parziale -- rsync $name: alcuni file non copiati (errori qui sopra)"
    elif [ $rc -ne 0 ] && [ $rc -ne 24 ]; then
        log "ERRORE: rsync $rc -- $name: versione $DAY NON salvata"
        exit 1
    fi
    b=$(sed -n 's/^Total transferred file size: \([0-9,]*\) bytes.*/\1/p' "$DEST/.stats" | tr -d ,)
    NEWB=$((NEWB + ${b:-0}))
}

copy METEO "$SRC_CODE" --exclude='/DATI/' --exclude='.git/' --exclude='__pycache__/'
copy METEO-dati "$SRC_DATA" \
    --exclude='/site/' --exclude='/logs/' --exclude='/*/logs/' --exclude='/*/data-downloaded/' \
    --exclude='/radar_out/' --exclude='/history_out/' --exclude='/history_cache/' \
    --exclude='__pycache__/' --exclude='*.lock' --exclude='*.tmp'
crontab -l 2>/dev/null | sed -n '/^# >>> METEO/,/^# <<< METEO/p' > "$WORK/crontab.txt"
rm -f "$DEST/.stats"

rm -rf "$DEST/$DAY"                # secondo run nello stesso giorno: sostituisce la versione
mv "$WORK" "$DEST/$DAY" || exit 1

# anti-cancellazione: l'archivio deve avere almeno il 90% dei file di prima
NF=$(nfile "$DEST/$DAY")
n=$(narch "$DEST/$DAY")
if [ -n "$PREV_ARCH" ] && [ $((n * 10)) -lt $((PREV_ARCH * 9)) ]; then
    echo "$DAY: archivio sceso da $PREV_ARCH a $n file" >> "$STOP"
fi

# tiene le ultime KEEP versioni: esce la piu' vecchia (i dati restano nelle successive)
if [ -f "$STOP" ]; then
    why=$(tail -1 "$STOP")
    log "ATTENZIONE: rotazione ferma -- $why, nessuna versione vecchia tolta. Se era voluto: rm $STOP"
elif [ $PARTIAL -eq 1 ]; then
    log "ATTENZIONE: copia parziale -- stanotte nessuna versione vecchia tolta"
else
    ls -1d "$DEST"/20??-??-?? 2>/dev/null | head -n -"$KEEP" | while read -r old; do
        rm -rf "$old" && log "tolta la versione piu' vecchia: ${old##*/}"
    done
fi

N=$(ls -1d "$DEST"/20??-??-?? 2>/dev/null | wc -l)
FREE=$(df -h --output=avail "$MNT" | tail -1 | tr -d ' ')
USE=$(df --output=pcent "$MNT" | tail -1 | tr -dc '0-9')
NEWMB=$(awk -v b=$NEWB 'BEGIN {printf "%.1f", b / 1048576}')
log "fatto in ${SECONDS}s: versione $DAY, $NEWMB MB nuovi, $NF file, $N versioni, liberi $FREE"
[ "${USE:-0}" -ge 90 ] && log "ATTENZIONE: chiavetta piena ${USE}% -- liberare spazio o ridurre KEEP"
exit 0
