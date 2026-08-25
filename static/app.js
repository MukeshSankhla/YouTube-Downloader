document.addEventListener('DOMContentLoaded', () => {
    // Elements
    const videoUrlInput = document.getElementById('video-url');
    const btnFetch = document.getElementById('btn-fetch');
    const btnFetchText = btnFetch.querySelector('.btn-text');
    const fetchSpinner = btnFetch.querySelector('.spinner');
    
    const errorMessage = document.getElementById('error-message');
    const infoPanel = document.getElementById('info-panel');
    const progressPanel = document.getElementById('progress-panel');
    const completedPanel = document.getElementById('completed-panel');
    
    const videoThumbnail = document.getElementById('video-thumbnail');
    const videoDuration = document.getElementById('video-duration');
    const videoTitle = document.getElementById('video-title');
    const videoChannel = document.getElementById('video-channel');
    
    const resolutionSelect = document.getElementById('resolution-select');
    const downloadPath = document.getElementById('download-path');
    
    const btnDownload = document.getElementById('btn-download');
    const btnCancel = document.getElementById('btn-cancel');
    const btnReset = document.getElementById('btn-reset');
    
    // Progress Elements
    const progressStatus = document.getElementById('progress-status');
    const progressPercent = document.getElementById('progress-percent');
    const progressBarFill = document.getElementById('progress-bar-fill');
    const statSpeed = document.getElementById('stat-speed');
    const statEta = document.getElementById('stat-eta');
    const statDownloaded = document.getElementById('stat-downloaded');
    
    let eventSource = null;
    let analyzedUrl = '';

    // Helpers
    const showError = (msg) => {
        errorMessage.textContent = msg;
        errorMessage.classList.remove('hidden');
    };

    const clearError = () => {
        errorMessage.textContent = '';
        errorMessage.classList.add('hidden');
    };

    const setFetchLoading = (isLoading) => {
        if (isLoading) {
            btnFetch.disabled = true;
            btnFetchText.classList.add('hidden');
            fetchSpinner.classList.remove('hidden');
            clearError();
        } else {
            btnFetch.disabled = false;
            btnFetchText.classList.remove('hidden');
            fetchSpinner.classList.add('hidden');
        }
    };

    // Analyze Link
    btnFetch.addEventListener('click', async () => {
        const url = videoUrlInput.value.trim();
        if (!url) {
            showError('Please paste a valid YouTube video URL first.');
            return;
        }

        setFetchLoading(true);
        infoPanel.classList.add('hidden');
        progressPanel.classList.add('hidden');
        completedPanel.classList.add('hidden');

        try {
            const response = await fetch('/api/info', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url })
            });
            
            const data = await response.json();
            
            if (!response.ok) {
                throw new Error(data.error || 'Failed to fetch video information.');
            }

            // Store analyzed URL
            analyzedUrl = url;

            // Populate Metadata
            videoThumbnail.src = data.thumbnail;
            videoDuration.textContent = data.duration;
            videoTitle.textContent = data.title;
            videoChannel.textContent = data.channel;

            // Populate Dropdown
            resolutionSelect.innerHTML = '';
            
            // Add automatic highest quality option
            const highestOpt = document.createElement('option');
            highestOpt.value = 'highest';
            highestOpt.textContent = 'Highest Available Quality (Auto)';
            resolutionSelect.appendChild(highestOpt);

            // Add dynamic resolutions
            if (data.resolutions && data.resolutions.length > 0) {
                data.resolutions.forEach(res => {
                    const opt = document.createElement('option');
                    opt.value = res.height;
                    opt.textContent = res.label;
                    resolutionSelect.appendChild(opt);
                });
            }

            // Add audio-only option
            const audioOpt = document.createElement('option');
            audioOpt.value = 'audio_only';
            audioOpt.textContent = 'Audio Only (MP3)';
            resolutionSelect.appendChild(audioOpt);

            // Display Info Panel
            infoPanel.classList.remove('hidden');
            // Scroll to details
            infoPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

        } catch (err) {
            showError(err.message);
        } finally {
            setFetchLoading(false);
        }
    });

    // Start Download
    btnDownload.addEventListener('click', async () => {
        const resolution = resolutionSelect.value;
        const savePath = downloadPath.value.trim();

        btnDownload.disabled = true;
        clearError();

        try {
            const response = await fetch('/api/download', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    url: analyzedUrl,
                    resolution: resolution,
                    download_path: savePath
                })
            });

            const data = await response.json();
            if (!response.ok) {
                throw new Error(data.error || 'Failed to start download process.');
            }

            // Hide details, show progress panel
            infoPanel.classList.add('hidden');
            progressPanel.classList.remove('hidden');
            progressPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

            // Establish Server-Sent Events stream
            startProgressStream();

        } catch (err) {
            btnDownload.disabled = false;
            showError(err.message);
        }
    });

    // Start Listening to Progress Updates
    const startProgressStream = () => {
        if (eventSource) {
            eventSource.close();
        }

        // Initialize progress UI fields
        progressStatus.textContent = 'Initiating download connection...';
        progressPercent.textContent = '0%';
        progressBarFill.style.width = '0%';
        statSpeed.textContent = '-- KB/s';
        statEta.textContent = '--:--';
        statDownloaded.textContent = '0 MB / -- MB';

        eventSource = new EventSource('/api/progress');

        eventSource.onmessage = (event) => {
            const data = JSON.parse(event.data);
            
            if (data.status === 'downloading' || data.status === 'processing') {
                progressStatus.textContent = data.message || 'Downloading...';
                
                const percentVal = data.percent !== undefined ? data.percent : 0;
                progressPercent.textContent = `${percentVal}%`;
                progressBarFill.style.width = `${percentVal}%`;
                
                if (data.speed) statSpeed.textContent = data.speed;
                if (data.eta) statEta.textContent = data.eta;
                
                if (data.downloaded && data.total) {
                    statDownloaded.textContent = `${data.downloaded} / ${data.total}`;
                } else if (data.downloaded) {
                    statDownloaded.textContent = `${data.downloaded}`;
                }
            }
            else if (data.status === 'completed') {
                eventSource.close();
                progressPanel.classList.add('hidden');
                completedPanel.classList.remove('hidden');
                btnDownload.disabled = false;
            }
            else if (data.status === 'cancelled') {
                eventSource.close();
                progressPanel.classList.add('hidden');
                showError('Download was cancelled by the user.');
                btnDownload.disabled = false;
            }
            else if (data.status === 'error') {
                eventSource.close();
                progressPanel.classList.add('hidden');
                showError(data.message || 'An error occurred during download.');
                btnDownload.disabled = false;
            }
        };

        eventSource.onerror = (err) => {
            console.error('SSE Error:', err);
            eventSource.close();
            progressPanel.classList.add('hidden');
            showError('Lost connection to the downloader. Check if the server is still running.');
            btnDownload.disabled = false;
        };
    };

    // Cancel Download
    btnCancel.addEventListener('click', async () => {
        btnCancel.disabled = true;
        try {
            await fetch('/api/cancel', { method: 'POST' });
        } catch (err) {
            console.error('Cancel request failed:', err);
        } finally {
            btnCancel.disabled = false;
        }
    });

    // Reset View
    btnReset.addEventListener('click', () => {
        completedPanel.classList.add('hidden');
        videoUrlInput.value = '';
        analyzedUrl = '';
    });
});
