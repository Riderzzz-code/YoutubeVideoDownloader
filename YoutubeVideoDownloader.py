import os
import subprocess
import threading
import tkinter as tk
import customtkinter as ctk
from tkinter import filedialog, messagebox
from yt_dlp import YoutubeDL

# Variables globales pour le suivi de la progression
current_progress = 0
is_downloading = False
download_completed = threading.Event()

# Durée (en secondes) de la vidéo analysée, None tant qu'aucune vidéo n'a été analysée
video_duration = None
analyzed_url = None


# Convertit un nombre de secondes en texte "h:mm:ss" ou "mm:ss"
def format_time(seconds):
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


# Récupère les infos de la vidéo (titre, durée) sans la télécharger
def analyze_video():
    url = video_url.get().strip()
    if not url:
        messagebox.showerror("Erreur", "Veuillez entrer une URL YouTube valide.")
        return

    analyze_button.configure(state="disabled")
    video_info_label.configure(text="Analyse de la vidéo en cours...")

    def analyze_thread():
        try:
            with YoutubeDL({'quiet': True, 'noplaylist': True, 'skip_download': True}) as ydl:
                info = ydl.extract_info(url, download=False)
            title = info.get('title', 'Vidéo')
            duration = info.get('duration')
            root.after(0, lambda: on_video_analyzed(url, title, duration))
        except Exception as e:
            root.after(0, lambda: video_info_label.configure(text="Impossible d'analyser la vidéo."))
            root.after(0, lambda: messagebox.showerror("Erreur", f"Impossible de récupérer les infos :\n{e}"))
        finally:
            root.after(0, lambda: analyze_button.configure(state="normal"))

    threading.Thread(target=analyze_thread, daemon=True).start()


# Configure les curseurs une fois la durée connue
def on_video_analyzed(url, title, duration):
    global video_duration, analyzed_url

    # L'URL a été modifiée pendant l'analyse : on ignore le résultat
    if url != video_url.get().strip():
        return

    if not duration:
        video_duration = None
        analyzed_url = None
        video_info_label.configure(text=f"{title}\n(durée inconnue : découpage indisponible)")
        range_frame.pack_forget()
        return

    video_duration = int(duration)
    analyzed_url = url
    video_info_label.configure(text=f"{title}\nDurée : {format_time(video_duration)}")

    for slider in (start_slider, end_slider):
        slider.configure(from_=0, to=video_duration, number_of_steps=max(video_duration, 1))
    start_slider.set(0)
    end_slider.set(video_duration)
    update_range_labels()
    range_frame.pack(after=video_info_label, pady=5, fill="x", padx=20)
    fit_window()


# Réinitialise la sélection quand l'URL change
def on_url_changed(*args):
    global video_duration, analyzed_url
    if analyzed_url is not None and video_url.get().strip() != analyzed_url:
        video_duration = None
        analyzed_url = None
        range_frame.pack_forget()
        video_info_label.configure(text="")


# Empêche le début de dépasser la fin (et inversement) et met à jour les textes
def on_start_moved(value):
    if value >= end_slider.get():
        start_slider.set(max(end_slider.get() - 1, 0))
    update_range_labels()


def on_end_moved(value):
    if value <= start_slider.get():
        end_slider.set(min(start_slider.get() + 1, video_duration or 0))
    update_range_labels()


def update_range_labels():
    start = int(start_slider.get())
    end = int(end_slider.get())
    start_value_label.configure(text=format_time(start))
    end_value_label.configure(text=format_time(end))
    range_summary_label.configure(text=f"Extrait : {format_time(start)} → {format_time(end)} "
                                       f"(durée {format_time(end - start)})")


# Renvoie (début, fin) si l'utilisateur a réduit la plage, sinon None (vidéo entière)
def get_selected_range():
    if video_duration is None:
        return None
    start = int(start_slider.get())
    end = int(end_slider.get())
    if start <= 0 and end >= video_duration:
        return None
    return start, end


# Fonction pour mettre à jour la progression (appelée par yt-dlp)
def progress_hook(d):
    global current_progress

    if d['status'] == 'downloading':
        # Calculer le pourcentage de progression
        total_bytes = d.get('total_bytes') or d.get('total_bytes_estimate', 0)
        downloaded_bytes = d.get('downloaded_bytes', 0)

        if total_bytes > 0:
            percentage = int((downloaded_bytes / total_bytes) * 100)
            # Mise à jour de la barre de progression seulement si la progression augmente
            if percentage > current_progress:
                current_progress = percentage
                progress_bar.set(percentage / 100)
                progress_label.configure(text=f"Progression : {percentage}%")
                root.update_idletasks()

    elif d['status'] == 'finished':
        progress_label.configure(text="Post-traitement en cours...")

    elif d['status'] == 'error':
        progress_label.configure(text="Erreur lors du téléchargement.")


# Suffixe du fichier complet temporaire, supprimé après le découpage
TEMP_MARKER = ".complet"


# Découpe localement le fichier téléchargé entre start et end (en secondes)
# precise=False : copie des flux, quasi instantané (coupe sur l'image clé la plus proche)
# precise=True  : ré-encodage de l'extrait, coupe exacte mais plus lent
def cut_file(src, dst, start, end, precise):
    duration = end - start
    cmd = ['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
           '-ss', str(start), '-i', src, '-t', str(duration), '-map', '0']
    if precise:
        cmd += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-c:a', 'aac', '-b:a', '192k']
    else:
        cmd += ['-c', 'copy']
    cmd += ['-progress', 'pipe:1', '-nostats', dst]

    root.after(0, lambda: progress_label.configure(text="Découpage de l'extrait..."))
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    # ffmpeg écrit "out_time_us=..." au fur et à mesure : on en déduit un pourcentage
    for line in process.stdout:
        if line.startswith('out_time_us=') and line.strip() != 'out_time_us=N/A':
            done = int(line.split('=')[1]) / 1_000_000
            percentage = max(0, min(100, int(done / duration * 100)))
            root.after(0, lambda p=percentage: (progress_bar.set(p / 100),
                                                progress_label.configure(text=f"Découpage : {p}%")))

    errors = process.stderr.read()
    if process.wait() != 0:
        if os.path.exists(dst):
            os.remove(dst)
        raise RuntimeError(f"ffmpeg n'a pas pu découper le fichier :\n{errors.strip()}")


# Fonction pour télécharger une vidéo ou un fichier MP3
def download_video():
    global current_progress, is_downloading

    # Empêcher les téléchargements multiples
    if is_downloading:
        return

    url = video_url.get()
    folder = folder_path.get()
    format_choice = format_var.get()  # Choix : "video" ou "audio"

    # Vérification des champs
    if not url.strip():
        messagebox.showerror("Erreur", "Veuillez entrer une URL YouTube valide.")
        return

    if not folder.strip():
        messagebox.showerror("Erreur", "Veuillez sélectionner un dossier de destination.")
        return

    # Réinitialiser la barre de progression
    current_progress = 0
    progress_bar.set(0)
    progress_label.configure(text="Préparation du téléchargement...")

    is_downloading = True
    download_button.configure(state="disabled")  # Désactiver le bouton pendant le téléchargement

    # Options de base pour yt-dlp
    ydl_opts = {
        'outtmpl': os.path.join(folder, '%(title)s.%(ext)s'),
        'progress_hooks': [progress_hook],
        'noplaylist': True,
    }

    # Découpage : ne télécharger que la plage choisie avec les curseurs
    selected_range = get_selected_range() if url.strip() == analyzed_url else None
    if selected_range:
        start, end = selected_range
        suffix = f" [{format_time(start)} - {format_time(end)}]".replace(":", "-")
        # On télécharge la vidéo entière normalement (rapide, avec progression),
        # sous un nom temporaire, puis on la découpe en local avec ffmpeg.
        ydl_opts['outtmpl'] = os.path.join(folder, f'%(title)s{suffix}{TEMP_MARKER}.%(ext)s')
        precise = precise_cut_var.get() and format_choice == "video"

    # Configurer les options selon le format choisi
    if format_choice == "audio":
        ydl_opts.update({
            'format': 'bestaudio/best',
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '320',
            }],
        })
    else:
        # Configuration pour la vidéo avec la qualité sélectionnée
        quality = quality_var.get()

        if quality == "1080p":
            format_spec = "bestvideo[height<=1080]+bestaudio/best[height<=1080]"
        elif quality == "720p":
            format_spec = "bestvideo[height<=720]+bestaudio/best[height<=720]"
        elif quality == "480p":
            format_spec = "bestvideo[height<=480]+bestaudio/best[height<=480]"
        else:
            format_spec = "bestvideo+bestaudio/best"

        ydl_opts.update({
            'format': format_spec,
            'merge_output_format': 'mp4'
        })

    # Fonction pour le thread de téléchargement
    def download_thread():
        global is_downloading, current_progress

        try:
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)

            if selected_range:
                full_path = info['requested_downloads'][0]['filepath']
                base, ext = os.path.splitext(full_path)
                cut_path = base[:-len(TEMP_MARKER)] + ext
                cut_file(full_path, cut_path, start, end, precise)
                os.remove(full_path)  # supprimer la vidéo entière, on ne garde que l'extrait

            # Mettre à jour l'interface après le téléchargement (dans le thread principal)
            root.after(0, lambda: progress_bar.set(1.0))  # Mettre à 100%
            root.after(0, lambda: progress_label.configure(text="Téléchargement terminé !"))
            root.after(0, lambda: messagebox.showinfo("Succès", f"Le fichier a été téléchargé dans :\n{folder}"))
            root.after(0, lambda: reset_progress())

        except Exception as e:
            # Gérer les erreurs dans le thread principal
            root.after(0, lambda: messagebox.showerror("Erreur", f"Une erreur s'est produite :\n{e}"))
            root.after(0, lambda: reset_progress())

        finally:
            is_downloading = False
            root.after(0, lambda: download_button.configure(state="normal"))

    # Démarrer le téléchargement dans un thread séparé
    threading.Thread(target=download_thread, daemon=True).start()


# Fonction pour réinitialiser la progression
def reset_progress():
    global current_progress
    current_progress = 0
    progress_bar.set(0)
    progress_label.configure(text="Progression : 0%")


# Fonction pour parcourir les dossiers
def browse_folder():
    folder_selected = filedialog.askdirectory()
    if folder_selected:
        folder_path.set(folder_selected)


# Fonction pour afficher/cacher le menu de qualité en fonction du choix de format
def toggle_quality_menu(*args):
    if format_var.get() == "video":
        # Placer le quality_frame après le format_frame
        quality_frame.pack(after=format_frame, pady=5)
    else:
        quality_frame.pack_forget()
    fit_window()


# Ajuste la taille de la fenêtre à son contenu (customtkinter impose sinon une taille fixe)
def fit_window():
    # "" = la fenêtre reprend sa taille naturelle et suit ensuite son contenu
    tk.Tk.wm_geometry(root, "")


# Création de l'interface principale
root = ctk.CTk()
root.title("Téléchargeur YouTube")

# Variables
video_url = ctk.StringVar()
folder_path = ctk.StringVar()
format_var = ctk.StringVar(value="video")  # Par défaut, "video"
quality_var = ctk.StringVar(value="720p")  # Par défaut, "720p"

# Observer les changements dans format_var
format_var.trace_add("write", toggle_quality_menu)
video_url.trace_add("write", on_url_changed)

# Widgets
title_label = ctk.CTkLabel(root, text="Téléchargeur de vidéos YouTube", font=ctk.CTkFont(size=20, weight="bold"))
title_label.pack(pady=10)

url_label = ctk.CTkLabel(root, text="URL de la vidéo YouTube :")
url_label.pack(pady=5)

url_frame = ctk.CTkFrame(root, fg_color="transparent")
url_frame.pack(pady=5)

url_entry = ctk.CTkEntry(url_frame, textvariable=video_url, width=400)
url_entry.pack(side="left", padx=5)
url_entry.bind("<Return>", lambda event: analyze_video())

analyze_button = ctk.CTkButton(url_frame, text="Analyser", width=90, command=analyze_video)
analyze_button.pack(side="left")

# Infos sur la vidéo (titre, durée)
video_info_label = ctk.CTkLabel(root, text="", wraplength=550)
video_info_label.pack(pady=2)

# Curseurs pour choisir le début et la fin de l'extrait (affichés après l'analyse)
range_frame = ctk.CTkFrame(root)
range_frame.grid_columnconfigure(1, weight=1)

ctk.CTkLabel(range_frame, text="Début :").grid(row=0, column=0, padx=10, pady=5, sticky="w")
start_slider = ctk.CTkSlider(range_frame, from_=0, to=1, command=on_start_moved)
start_slider.grid(row=0, column=1, padx=5, pady=5, sticky="ew")
start_value_label = ctk.CTkLabel(range_frame, text="00:00", width=70)
start_value_label.grid(row=0, column=2, padx=10, pady=5)

ctk.CTkLabel(range_frame, text="Fin :").grid(row=1, column=0, padx=10, pady=5, sticky="w")
end_slider = ctk.CTkSlider(range_frame, from_=0, to=1, command=on_end_moved)
end_slider.grid(row=1, column=1, padx=5, pady=5, sticky="ew")
end_value_label = ctk.CTkLabel(range_frame, text="00:00", width=70)
end_value_label.grid(row=1, column=2, padx=10, pady=5)

range_summary_label = ctk.CTkLabel(range_frame, text="")
range_summary_label.grid(row=2, column=0, columnspan=3, pady=5)

precise_cut_var = ctk.BooleanVar(value=False)
precise_cut_check = ctk.CTkCheckBox(range_frame, text="Coupe précise à la seconde (vidéo : ré-encode l'extrait, plus lent)",
                                    variable=precise_cut_var)
precise_cut_check.grid(row=3, column=0, columnspan=3, pady=(0, 8))

folder_label = ctk.CTkLabel(root, text="Dossier de destination :")
folder_label.pack(pady=5)

folder_frame = ctk.CTkFrame(root)
folder_frame.pack(pady=5)

folder_entry = ctk.CTkEntry(folder_frame, textvariable=folder_path, width=300)
folder_entry.pack(side="left", padx=5)

browse_button = ctk.CTkButton(folder_frame, text="Parcourir", command=browse_folder)
browse_button.pack(side="left")

# Options pour choisir entre vidéo et audio
format_label = ctk.CTkLabel(root, text="Choisissez le format :")
format_label.pack(pady=10)

format_frame = ctk.CTkFrame(root)
format_frame.pack(pady=5)

video_radio = ctk.CTkRadioButton(format_frame, text="Vidéo (MP4)", variable=format_var, value="video")
video_radio.pack(side="left", padx=10)

audio_radio = ctk.CTkRadioButton(format_frame, text="Audio (MP3)", variable=format_var, value="audio")
audio_radio.pack(side="left", padx=10)

# Menu déroulant pour choisir la qualité vidéo (visible uniquement quand "video" est sélectionné)
quality_frame = ctk.CTkFrame(root)
# Ne pas afficher le frame par défaut, la fonction toggle_quality_menu s'en chargera

quality_label = ctk.CTkLabel(quality_frame, text="Qualité vidéo :")
quality_label.pack(side="left", padx=5)

quality_menu = ctk.CTkOptionMenu(quality_frame, variable=quality_var, values=["480p", "720p", "1080p"])
quality_menu.pack(side="left", padx=5)

# Bouton de téléchargement
download_button = ctk.CTkButton(root, text="Télécharger", command=download_video, fg_color="green",
                                hover_color="darkgreen")
download_button.pack(pady=15)

# Barre de progression
progress_frame = ctk.CTkFrame(root)
progress_frame.pack(pady=(10, 20), fill="x", padx=20)

progress_bar = ctk.CTkProgressBar(progress_frame, width=500)
progress_bar.pack(pady=5)
progress_bar.set(0)  # Initialiser à 0

progress_label = ctk.CTkLabel(progress_frame, text="Progression : 0%")
progress_label.pack(pady=5)

# Appeler toggle_quality_menu pour initialiser correctement l'affichage du menu de qualité
toggle_quality_menu()

# Lancement de l'interface
root.mainloop()