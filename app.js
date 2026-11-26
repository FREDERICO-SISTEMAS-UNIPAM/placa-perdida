/**
 * Lógica Principal - Placa Perdida
 * Máscaras, busca em tempo real, integração WhatsApp, sincronização em nuvem e QR Code.
 */

class PlacaApp {
  constructor() {
    this.currentPlateInView = null;
    this.adsCatalog = null;
    this.displayedAds = [];
    this.currentSponsorIndex = 0;
    this.isPreviewMode = false;
    this.previewNotFoundNotified = false;
    this.rotationTimer = null;
    this.rotationPaused = false;
    this.sponsorObserver = null;
    this.sponsorHoverBound = false;
    this.init();
  }

  init() {
    this.setupPlateInputWatchers();
    this.setupPhoneMasks();
    this.initAds();
    
    // Verifica parâmetros de URL
    const urlParams = new URLSearchParams(window.location.search);
    
    // Importação direta via payload codificado (ex: vindo de QR Code ou link compartilhado)
    const importPayload = urlParams.get('import');
    if (importPayload) {
      const veiculoImportado = window.placaDB.importFromPayload(importPayload);
      if (veiculoImportado) {
        this.showToast(`Veículo ${veiculoImportado.placa} recebido e sincronizado no seu celular!`, 'success');
        this.fillSearch(veiculoImportado.placa);
        return;
      }
    }

    // Busca direta por parâmetro ?p=ABC1234
    const initialPlate = urlParams.get('p') || urlParams.get('placa');
    if (initialPlate) {
      this.fillSearch(initialPlate);
    }
  }

  // Monitora digitação na barra de busca para atualizar a placa gráfica em tempo real
  setupPlateInputWatchers() {
    const searchInput = document.getElementById('plateSearchInput');
    const plateLiveText = document.getElementById('plateLiveText');
    const plateVisualDisplay = document.getElementById('plateVisualDisplay');

    if (searchInput) {
      searchInput.addEventListener('input', (e) => {
        let val = e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '');
        
        // Auto-formatação se for padrão antigo
        if (val.length === 7 && /^[A-Z]{3}[0-9]{4}$/.test(val)) {
          e.target.value = `${val.slice(0, 3)}-${val.slice(3)}`;
        } else {
          e.target.value = val;
        }

        // Atualiza a placa gráfica
        const clean = val.slice(0, 7);
        if (plateLiveText) {
          plateLiveText.textContent = clean || 'PLACA';
        }

        // Alterna entre estilo Mercosul e estilo cinza antigo
        if (plateVisualDisplay) {
          if (/^[A-Z]{3}[0-9]{4}$/.test(clean)) {
            plateVisualDisplay.classList.add('plate-old');
          } else {
            plateVisualDisplay.classList.remove('plate-old');
          }
        }
      });
    }

    // Monitora também o campo de cadastro
    const regPlateInput = document.getElementById('regPlate');
    if (regPlateInput) {
      regPlateInput.addEventListener('input', (e) => {
        let val = e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '');
        if (val.length === 7 && /^[A-Z]{3}[0-9]{4}$/.test(val)) {
          e.target.value = `${val.slice(0, 3)}-${val.slice(3)}`;
        } else {
          e.target.value = val;
        }
      });
    }
  }

  // Máscara inteligente para telefone celular brasileiro
  setupPhoneMasks() {
    const phoneInput = document.getElementById('regWhatsapp');
    if (phoneInput) {
      phoneInput.addEventListener('input', (e) => {
        let v = e.target.value.replace(/\D/g, '');
        if (v.length > 11) v = v.slice(0, 11);

        if (v.length > 10) {
          e.target.value = `(${v.slice(0, 2)}) ${v.slice(2, 7)}-${v.slice(7)}`;
        } else if (v.length > 6) {
          e.target.value = `(${v.slice(0, 2)}) ${v.slice(2, 6)}-${v.slice(6)}`;
        } else if (v.length > 2) {
          e.target.value = `(${v.slice(0, 2)}) ${v.slice(2)}`;
        } else if (v.length > 0) {
          e.target.value = `(${v}`;
        }
      });
    }
  }

  // Preenche a busca rapidamente ao clicar nas tags de exemplo
  fillSearch(plate) {
    const input = document.getElementById('plateSearchInput');
    if (input) {
      input.value = plate;
      input.dispatchEvent(new Event('input'));
      this.handleSearch();
      
      const searchSection = document.getElementById('searchSection');
      if (searchSection) {
        searchSection.scrollIntoView({ behavior: 'smooth' });
      }
    }
  }

  // Executa a busca de placa no banco de dados (async com suporte a nuvem)
  async handleSearch() {
    const input = document.getElementById('plateSearchInput');
    if (!input || !input.value.trim()) {
      this.showToast('Por favor, digite uma placa para buscar.', 'error');
      return;
    }

    const query = input.value.trim();
    const resultsSection = document.getElementById('resultsSection');
    const container = document.getElementById('resultsContainer');
    if (!resultsSection || !container) return;

    // Feedback visual de carregamento
    resultsSection.style.display = 'block';
    container.innerHTML = `
      <div class="result-card" style="text-align: center; padding: 30px;">
        <div style="font-size: 2rem; margin-bottom: 10px;">⏳</div>
        <p style="color: var(--text-muted);">Consultando placa na rede e na nuvem...</p>
      </div>
    `;

    const veiculo = await window.placaDB.buscarPlaca(query);
    this.currentPlateInView = veiculo;

    if (veiculo) {
      const placaFormatada = window.placaDB.formatPlate(veiculo.placa);
      const isMercosul = window.placaDB.isMercosul(veiculo.placa);

      // Formata telefone visível
      const tel = veiculo.whatsapp;
      const telFormatado = tel.length === 11 
        ? `(${tel.slice(0, 2)}) ${tel.slice(2, 7)}-${tel.slice(7)}` 
        : tel;

      container.innerHTML = `
        <div class="result-card" id="cardFound">
          <div class="result-header">
            <div>
              <span class="result-status-badge">✔ Proprietário Cadastrado</span>
              <h2 style="font-size: 1.8rem; font-weight: 800; margin-top: 8px;">
                ${placaFormatada}
                <span style="font-size: 0.9rem; font-weight: 500; color: var(--text-muted);">
                  (${isMercosul ? 'Padrão Mercosul' : 'Padrão Tradicional'})
                </span>
              </h2>
            </div>
            
            <div style="display: flex; gap: 8px; flex-wrap: wrap;">
              <button class="quick-tag-btn" style="padding: 8px 14px; font-size: 0.85rem; background: hsla(188, 94%, 48%, 0.15); border-color: var(--accent-cyan);" onclick="window.app.openShareModal()">
                📲 Abrir no Celular / QR Code
              </button>
              <button class="quick-tag-btn" style="padding: 8px 14px; font-size: 0.85rem;" onclick="window.app.openManageModal('${veiculo.placa}')">
                ⚙️ Gerenciar
              </button>
            </div>
          </div>

          <!-- Grade de Informações do Veículo -->
          <div class="result-details-grid">
            <div class="detail-item">
              <div class="detail-label">Proprietário / Contato</div>
              <div class="detail-value">${this.escapeHtml(veiculo.proprietario)}</div>
            </div>
            <div class="detail-item">
              <div class="detail-label">WhatsApp</div>
              <div class="detail-value" style="color: var(--accent-emerald); font-family: var(--font-mono);">
                ${telFormatado}
              </div>
            </div>
            <div class="detail-item">
              <div class="detail-label">Veículo</div>
              <div class="detail-value">
                ${veiculo.tipo} ${veiculo.modelo ? '• ' + this.escapeHtml(veiculo.modelo) : ''}
              </div>
            </div>
            <div class="detail-item">
              <div class="detail-label">Cidade / Estado</div>
              <div class="detail-value">
                ${this.escapeHtml(veiculo.cidade)} / ${veiculo.estado}
              </div>
            </div>
          </div>

          <!-- Painel de Disparo de WhatsApp -->
          <div class="actions-panel">
            <h3 class="actions-title">
              <span>💬</span> Escolha o motivo do contato e envie no WhatsApp:
            </h3>
            <p class="actions-subtitle">
              Ao clicar no botão, a conversa será aberta automaticamente no WhatsApp com a mensagem pronta.
            </p>

            <div class="location-input-group">
              <label for="resultLocationInput">Onde você está? (Opcional - será adicionado à mensagem):</label>
              <input 
                type="text" 
                id="resultLocationInput" 
                class="location-input" 
                placeholder="Ex: Rua Major Gote, Centro - em frente à farmácia"
              >
            </div>

            <div class="whatsapp-buttons-grid">
              
              <!-- Botão 1: Achei sua placa -->
              <button class="wa-btn wa-btn-lost" onclick="window.app.sendWhatsApp('lost')">
                <span class="wa-btn-icon">🔍</span>
                <span class="wa-btn-content">
                  <span class="wa-btn-title">Achei sua Placa Perdida</span>
                  <span class="wa-btn-desc">Avisar que achou e onde combinam</span>
                </span>
              </button>

              <!-- Botão 2: Alarme Disparado -->
              <button class="wa-btn wa-btn-alarm" onclick="window.app.sendWhatsApp('alarm')">
                <span class="wa-btn-icon">🚨</span>
                <span class="wa-btn-content">
                  <span class="wa-btn-title">Alarme Disparado</span>
                  <span class="wa-btn-desc">Avisar que o carro está disparando</span>
                </span>
              </button>

              <!-- Botão 3: Esbarrão no Veículo -->
              <button class="wa-btn wa-btn-bump" onclick="window.app.sendWhatsApp('bump')">
                <span class="wa-btn-icon">🚗💥</span>
                <span class="wa-btn-content">
                  <span class="wa-btn-title">Esbarrei no seu Veículo</span>
                  <span class="wa-btn-desc">Assumir o dano e acertar conserto</span>
                </span>
              </button>

              <!-- Botão 4: Farol / Vidro Aberto -->
              <button class="wa-btn wa-btn-warning" onclick="window.app.sendWhatsApp('warning')">
                <span class="wa-btn-icon">💡</span>
                <span class="wa-btn-content">
                  <span class="wa-btn-title">Vidro Aberto / Farol Aceso</span>
                  <span class="wa-btn-desc">Aviso preventivo ao condutor</span>
                </span>
              </button>

              <!-- Botão 5: Mensagem Personalizada -->
              <button class="wa-btn wa-btn-custom" onclick="window.app.sendWhatsApp('custom')">
                <span class="wa-btn-icon">✍️</span>
                <span class="wa-btn-content">
                  <span class="wa-btn-title">Mensagem Personalizada</span>
                  <span class="wa-btn-desc">Escreva seu próprio aviso</span>
                </span>
              </button>

            </div>
          </div>
        </div>
      `;
      this.showToast('Veículo localizado com sucesso!', 'success');
    } else {
      const placaFormatada = window.placaDB.formatPlate(query);
      container.innerHTML = `
        <div class="result-card not-found-card" id="cardNotFound">
          <div class="not-found-icon">🔎</div>
          <h2 class="not-found-title">Placa "${placaFormatada}" não encontrada</h2>
          <p class="not-found-text">
            Esta placa ainda não foi cadastrada na nossa rede comunitária voluntária.
            Se você é o proprietário deste veículo, cadastre agora gratuitamente em menos de 1 minuto para ser avisado sempre que necessário!
          </p>
          <button class="btn-primary-action" onclick="window.app.prepareRegisterWithPlate('${query}')">
            <span>➕</span> Cadastrar Placa "${placaFormatada}" Agora
          </button>
        </div>
      `;
      this.showToast('Placa não encontrada na base.', 'info');
    }

    resultsSection.scrollIntoView({ behavior: 'smooth' });
  }

  // Prepara formulário de cadastro com a placa que não foi encontrada
  prepareRegisterWithPlate(plate) {
    const regInput = document.getElementById('regPlate');
    if (regInput) {
      regInput.value = plate.toUpperCase();
      regInput.dispatchEvent(new Event('input'));
    }
    const regSection = document.getElementById('registerSection');
    if (regSection) {
      regSection.scrollIntoView({ behavior: 'smooth' });
    }
  }

  // Constrói e abre a mensagem formatada no WhatsApp
  sendWhatsApp(actionType) {
    if (!this.currentPlateInView) return;

    const v = this.currentPlateInView;
    const placaFmt = window.placaDB.formatPlate(v.placa);
    const dono = v.proprietario || 'Amigo(a)';
    const modelo = v.modelo ? ` (${v.modelo})` : '';

    const locationInput = document.getElementById('resultLocationInput');
    const local = locationInput && locationInput.value.trim() 
      ? ` no local: "${locationInput.value.trim()}"` 
      : '';

    let mensagem = '';

    switch (actionType) {
      case 'lost':
        mensagem = `Olá ${dono}! Encontrei a placa do seu veículo ${placaFmt}${modelo}${local}. Encontrei seu contato cadastrado no site Placa Perdida! Por favor, me responda aqui para combinarmos a devolução.`;
        break;

      case 'alarm':
        mensagem = `Olá ${dono}! Vi o seu veículo de placa ${placaFmt}${modelo}${local} com o alarme disparado. Achei seu contato no site Placa Perdida e resolvi te avisar para evitar transtornos ou descarregar a bateria!`;
        break;

      case 'bump':
        mensagem = `Olá ${dono}! Infelizmente acabei dando um esbarrão no seu veículo de placa ${placaFmt}${modelo}${local}. Como não encontrei você no local, pesquisei sua placa no site Placa Perdida para te avisar com honestidade. Me chame aqui para combinarmos o conserto do estrago!`;
        break;

      case 'warning':
        mensagem = `Olá ${dono}! Passei pelo seu veículo placa ${placaFmt}${modelo}${local} e reparei que está com o farol aceso ou vidro aberto. Te localizei pelo Placa Perdida para avisar por segurança!`;
        break;

      case 'custom':
      default:
        const textoCustom = prompt('Digite a mensagem que deseja enviar ao proprietário:');
        if (!textoCustom) return;
        mensagem = `Olá ${dono}! Sobre o seu veículo placa ${placaFmt}${modelo}${local}: ${textoCustom}`;
        break;
    }

    const tel = v.whatsapp.startsWith('55') ? v.whatsapp : `55${v.whatsapp}`;
    const url = `https://wa.me/${tel}?text=${encodeURIComponent(mensagem)}`;
    
    // Abre a conversa no WhatsApp
    window.open(url, '_blank');
  }

  // Cadastro de novo veículo
  async handleRegister() {
    const regPlate = document.getElementById('regPlate').value;
    const regType = document.getElementById('regType').value;
    const regModel = document.getElementById('regModel').value;
    const regColor = document.getElementById('regColor').value;
    const regOwner = document.getElementById('regOwner').value;
    const regWhatsapp = document.getElementById('regWhatsapp').value;
    const regCity = document.getElementById('regCity').value;
    const regState = document.getElementById('regState').value;
    const regPin = document.getElementById('regPin').value;
    const regConsent = document.getElementById('regConsent').checked;

    if (!regConsent) {
      this.showToast('É necessário aceitar os termos de utilidade pública.', 'error');
      return;
    }

    try {
      const novo = await window.placaDB.cadastrar({
        placa: regPlate,
        tipo: regType,
        modelo: regModel,
        cor: regColor,
        proprietario: regOwner,
        whatsapp: regWhatsapp,
        cidade: regCity,
        estado: regState,
        pin: regPin
      });

      this.showToast(`Veículo ${novo.placa} cadastrado com sucesso!`, 'success');
      
      // Limpa formulário
      document.getElementById('vehicleRegisterForm').reset();

      // Executa a busca imediatamente para mostrar o resultado ao usuário
      await this.fillSearch(novo.placa);

      // Abre automaticamente a opção de sincronizar no celular
      setTimeout(() => {
        this.openShareModal();
      }, 700);

    } catch (err) {
      this.showToast(err.message, 'error');
    }
  }

  // Modal de Compartilhamento / QR Code
  openShareModal() {
    if (!this.currentPlateInView) return;
    const v = this.currentPlateInView;
    const payload = window.placaDB.createSharePayload(v);
    
    // Constrói link direto
    const baseUrl = window.location.origin + window.location.pathname;
    const directUrl = `${baseUrl}?import=${payload}`;

    const linkInput = document.getElementById('shareLinkInput');
    const qrImg = document.getElementById('shareQrImage');
    const modal = document.getElementById('shareModal');

    if (linkInput) linkInput.value = directUrl;
    if (qrImg) {
      qrImg.src = `https://api.qrserver.com/v1/create-qr-code/?size=250x250&data=${encodeURIComponent(directUrl)}`;
    }
    if (modal) modal.classList.add('active');
  }

  closeShareModal() {
    const modal = document.getElementById('shareModal');
    if (modal) modal.classList.remove('active');
  }

  copyShareLink() {
    const linkInput = document.getElementById('shareLinkInput');
    if (linkInput && linkInput.value) {
      navigator.clipboard.writeText(linkInput.value).then(() => {
        this.showToast('Link copiado! Cole no WhatsApp ou abra no celular.', 'success');
      }).catch(() => {
        linkInput.select();
        document.execCommand('copy');
        this.showToast('Link copiado!', 'success');
      });
    }
  }

  // Modal de Nuvem Global (Firebase)
  openCloudModal() {
    const modal = document.getElementById('cloudModal');
    const input = document.getElementById('firebaseUrlInput');
    if (input) {
      input.value = window.placaDB.getFirebaseUrl();
    }
    if (modal) modal.classList.add('active');
  }

  closeCloudModal() {
    const modal = document.getElementById('cloudModal');
    if (modal) modal.classList.remove('active');
  }

  saveCloudUrl() {
    const input = document.getElementById('firebaseUrlInput');
    const val = input ? input.value : '';
    const saved = window.placaDB.setFirebaseUrl(val);

    if (saved) {
      this.showToast('Banco em nuvem conectado com sucesso!', 'success');
    } else {
      this.showToast('Modo de nuvem desativado. Usando armazenamento local e QR Code.', 'info');
    }
    this.closeCloudModal();
  }

  // Modais de Gerenciamento & PIN
  openManageModal(placa) {
    this.plateToManage = placa;
    const modal = document.getElementById('manageModal');
    const pinInput = document.getElementById('managePinInput');
    if (pinInput) pinInput.value = '';
    if (modal) modal.classList.add('active');
  }

  closeManageModal() {
    const modal = document.getElementById('manageModal');
    if (modal) modal.classList.remove('active');
  }

  async deleteCurrentPlate() {
    const pin = document.getElementById('managePinInput').value;
    if (!pin) {
      this.showToast('Digite o PIN de 4 dígitos para autorizar a exclusão.', 'error');
      return;
    }

    if (!confirm('Tem certeza que deseja remover o cadastro desta placa da rede?')) {
      return;
    }

    try {
      await window.placaDB.excluir(this.plateToManage, pin);
      this.showToast('Cadastro excluído com sucesso.', 'info');
      this.closeManageModal();
      
      const resultsSection = document.getElementById('resultsSection');
      if (resultsSection) resultsSection.style.display = 'none';
    } catch (err) {
      this.showToast(err.message, 'error');
    }
  }

  async handleManageAction() {
    const pin = document.getElementById('managePinInput').value;
    if (!pin) {
      this.showToast('Digite seu PIN.', 'error');
      return;
    }

    const veiculo = await window.placaDB.buscarPlaca(this.plateToManage);
    if (!veiculo || veiculo.pin !== pin.trim()) {
      this.showToast('PIN incorreto.', 'error');
      return;
    }

    this.showToast('PIN autenticado! Preenchendo dados no formulário para edição.', 'success');
    this.closeManageModal();

    // Carrega dados no formulário de cadastro para reenvio
    document.getElementById('regPlate').value = window.placaDB.formatPlate(veiculo.placa);
    document.getElementById('regType').value = veiculo.tipo;
    document.getElementById('regModel').value = veiculo.modelo || '';
    document.getElementById('regColor').value = veiculo.cor || '';
    document.getElementById('regOwner').value = veiculo.proprietario;
    document.getElementById('regCity').value = veiculo.cidade;
    document.getElementById('regState').value = veiculo.estado;
    document.getElementById('regPin').value = veiculo.pin;
    
    const w = veiculo.whatsapp;
    if (w.length === 11) {
      document.getElementById('regWhatsapp').value = `(${w.slice(0, 2)}) ${w.slice(2, 7)}-${w.slice(7)}`;
    } else {
      document.getElementById('regWhatsapp').value = w;
    }

    await window.placaDB.excluir(veiculo.placa, pin);

    const regSection = document.getElementById('registerSection');
    if (regSection) regSection.scrollIntoView({ behavior: 'smooth' });
  }

  // Modais de Anúncios
  openAdModal() {
    const modal = document.getElementById('adModal');
    if (modal) modal.classList.add('active');
  }

  closeAdModal() {
    const modal = document.getElementById('adModal');
    if (modal) modal.classList.remove('active');
  }

  contactAdminForAds() {
    const cfg = this.adsCatalog || window.ADS_CONFIG || {};
    const adminTel = this.cleanPhoneDigits(cfg.adminWhatsApp || '5534999999999');
    const msg = 'Olá! Acessei o site Achou Placa e tenho interesse em anunciar minha empresa no espaço publicitário.';
    window.open(`https://wa.me/${adminTel}?text=${encodeURIComponent(msg)}`, '_blank');
  }

  // ==========================================================================
  // Sistema Dinâmico de Anunciantes (data/anunciantes.json + Rodízio + ?preview=)
  // ==========================================================================
  hasValue(val) {
    return val !== null && val !== undefined && String(val).trim() !== '';
  }

  cleanPhoneDigits(raw) {
    if (!this.hasValue(raw)) return '';
    let digits = String(raw).replace(/\D/g, '');
    if ((digits.length === 10 || digits.length === 11) && !digits.startsWith('55')) {
      digits = `55${digits}`;
    }
    return digits;
  }

  sanitizeUrl(url) {
    if (!this.hasValue(url)) return '';
    const trimmed = String(url).trim();
    if (/^(https?:\/\/|tel:|mailto:)/i.test(trimmed)) return trimmed;
    if (/^[a-zA-Z0-9._\-/]+$/.test(trimmed) && !trimmed.includes('..')) return trimmed;
    return '';
  }

  buildWhatsAppUrl(whatsapp, mensagem) {
    const digits = this.cleanPhoneDigits(whatsapp);
    if (!digits) return '';
    if (this.hasValue(mensagem)) {
      return `https://wa.me/${digits}?text=${encodeURIComponent(String(mensagem).trim())}`;
    }
    return `https://wa.me/${digits}`;
  }

  buildInstagramInfo(instagram) {
    if (!this.hasValue(instagram)) return null;
    const raw = String(instagram).trim();
    if (/^https?:\/\//i.test(raw)) {
      const safe = this.sanitizeUrl(raw);
      if (!safe) return null;
      const match = safe.match(/instagram\.com\/([^/?#]+)/i);
      const label = match ? `@${match[1]}` : 'Instagram';
      return { url: safe, label };
    }
    const handle = raw.replace(/^@+/, '').replace(/\/+$/, '').trim();
    if (!handle) return null;
    return {
      url: `https://instagram.com/${encodeURIComponent(handle)}`,
      label: `@${handle}`
    };
  }

  normalizeAdRecord(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const str = (v) => (this.hasValue(v) ? String(v).trim() : '');
    const servicos = Array.isArray(raw.servicos)
      ? raw.servicos.map(s => str(s)).filter(Boolean)
      : [];

    return {
      slug: str(raw.slug || raw.id),
      ativo: Boolean(raw.ativo),
      nome: str(raw.nome || raw.titulo),
      categoria: str(raw.categoria),
      slogan: str(raw.slogan || raw.descricao),
      logoUrl: this.sanitizeUrl(raw.logoUrl),
      endereco: str(raw.endereco),
      googleMapsUrl: this.sanitizeUrl(raw.googleMapsUrl || raw.rotaUrl),
      horarioFuncionamento: str(raw.horarioFuncionamento),
      whatsapp: this.cleanPhoneDigits(raw.whatsapp || raw.linkWhatsApp),
      mensagemWhatsapp: str(raw.mensagemWhatsapp || raw.mensagemPadrao),
      instagram: str(raw.instagram),
      ctaTexto: str(raw.ctaTexto || raw.ctaText),
      validadeContrato: str(raw.validadeContrato),
      tema: str(raw.tema || 'padrao').toLowerCase(),
      icone: str(raw.icone),
      tag: str(raw.tag),
      telefoneFixo: str(raw.telefoneFixo),
      telefoneFixoTexto: str(raw.telefoneFixoTexto),
      avaliacao: str(raw.avaliacao),
      servicos
    };
  }

  normalizeCatalog(rawCatalog) {
    if (!rawCatalog || typeof rawCatalog !== 'object') return null;
    const rawList = Array.isArray(rawCatalog.anunciantes)
      ? rawCatalog.anunciantes
      : Array.isArray(rawCatalog.banners)
        ? rawCatalog.banners.map(b => ({ ...b, ativo: b.ativo !== false }))
        : [];

    return {
      siteUrl: this.hasValue(rawCatalog.siteUrl) ? String(rawCatalog.siteUrl).trim() : 'https://achouplaca.com.br',
      adminWhatsApp: this.hasValue(rawCatalog.adminWhatsApp) ? String(rawCatalog.adminWhatsApp).trim() : '5534999999999',
      adminName: this.hasValue(rawCatalog.adminName) ? String(rawCatalog.adminName).trim() : 'Equipe Comercial Achou Placa',
      rodizioSegundos: Number(rawCatalog.rodizioSegundos) > 0 ? Number(rawCatalog.rodizioSegundos) : 8,
      anunciantes: rawList.map(item => this.normalizeAdRecord(item)).filter(ad => ad && ad.nome)
    };
  }

  initAds() {
    const isHttp = window.location.protocol === 'http:' || window.location.protocol === 'https:';

    // 1) Preload síncrono imediato via ads-config.js (evita flash e funciona offline/file://)
    const preloaded = this.normalizeCatalog(window.ADS_CONFIG);
    if (preloaded) {
      this.applyAdsCatalog(preloaded, isHttp);
    }

    // 2) Em HTTP/HTTPS (Cloudflare Pages / servidor local), busca sempre data/anunciantes.json atualizado
    if (isHttp) {
      fetch('data/anunciantes.json', { cache: 'no-store' })
        .then(res => (res.ok ? res.json() : null))
        .then(data => {
          const fresh = this.normalizeCatalog(data);
          if (!fresh) {
            this.flushPendingPreviewNotice();
            return;
          }
          const prevSig = this.adsCatalog ? JSON.stringify(this.adsCatalog) : '';
          const nextSig = JSON.stringify(fresh);
          if (nextSig !== prevSig) {
            this.applyAdsCatalog(fresh, false);
          } else {
            this.flushPendingPreviewNotice();
          }
        })
        .catch(() => {
          // Mantém o preload do ads-config.js silenciosamente em caso de indisponibilidade
          this.flushPendingPreviewNotice();
        });
    }
  }

  flushPendingPreviewNotice() {
    if (this.pendingUnknownPreviewSlug && !this.previewNotFoundNotified) {
      this.previewNotFoundNotified = true;
      const safeSlug = this.escapeHtml(this.pendingUnknownPreviewSlug);
      this.pendingUnknownPreviewSlug = null;
      this.showToast(`Anunciante "${safeSlug}" não encontrado para demonstração. Exibindo anunciante ativo.`, 'info');
    }
  }

  applyAdsCatalog(catalog, deferUnknownPreviewToast = false) {
    this.adsCatalog = catalog;

    const urlParams = new URLSearchParams(window.location.search);
    const previewParam = (urlParams.get('preview') || '').trim().toLowerCase();

    if (previewParam) {
      const encontrado = catalog.anunciantes.find(ad => ad.slug.toLowerCase() === previewParam);
      if (encontrado) {
        this.isPreviewMode = true;
        this.pendingUnknownPreviewSlug = null;
        this.displayedAds = [encontrado];
      } else {
        this.isPreviewMode = false;
        this.displayedAds = catalog.anunciantes.filter(ad => ad.ativo);
        this.pendingUnknownPreviewSlug = previewParam;
        if (!deferUnknownPreviewToast) {
          this.flushPendingPreviewNotice();
        }
      }
    } else {
      this.isPreviewMode = false;
      this.pendingUnknownPreviewSlug = null;
      this.displayedAds = catalog.anunciantes.filter(ad => ad.ativo);
    }

    this.currentSponsorIndex = 0;
    this.renderSponsorHero();
    this.renderSponsorSticky();
    this.renderAds();
    this.setupSponsorStickyObserver();
    this.setupSponsorRotation();
  }

  getThemeClass(ad) {
    if (!ad) return 'theme-default';
    if (ad.tema === 'enigma') return 'theme-enigma';
    if (ad.tema === 'moto') return 'theme-moto';
    return 'theme-default';
  }

  renderDemoBadgeHtml() {
    if (!this.isPreviewMode) return '';
    return `<span class="demo-mode-badge" title="Prévia personalizada via parâmetro ?preview="><span class="demo-mode-dot"></span>Modo Demonstração</span>`;
  }

  renderSponsorHero(animate = false) {
    const hero = document.getElementById('sponsorHero');
    if (!hero) return;

    if (!this.displayedAds.length) {
      hero.hidden = true;
      hero.innerHTML = '';
      hero.className = 'sponsor-hero';
      return;
    }

    const total = this.displayedAds.length;
    const idx = ((this.currentSponsorIndex % total) + total) % total;
    const ad = this.displayedAds[idx];
    const themeClass = this.getThemeClass(ad);

    const waUrl = this.buildWhatsAppUrl(ad.whatsapp, ad.mensagemWhatsapp);
    const igInfo = this.buildInstagramInfo(ad.instagram);
    const telHref = this.hasValue(ad.telefoneFixo) ? this.sanitizeUrl(`tel:${ad.telefoneFixo}`) : '';
    const mapsUrl = ad.googleMapsUrl;

    // Kicker + categoria + tag Modo Demonstração
    const kickerParts = ['Oferecimento oficial'];
    if (this.hasValue(ad.categoria)) {
      kickerParts.push(this.escapeHtml(ad.categoria));
    }

    // Bloco de marca (logo opcional + nome / tipografia especial Enigma)
    let brandHtml = '';
    if (themeClass === 'theme-enigma' && !this.hasValue(ad.logoUrl)) {
      const palavras = ad.nome.split(/\s+/);
      const linha1 = palavras.length > 1 ? palavras[0].toUpperCase() : ad.nome.toUpperCase();
      const linha2 = palavras.length > 1 ? palavras.slice(1).join(' ') : '';
      const badgeHtml = this.hasValue(ad.tag)
        ? `<span class="sponsor-badge">${this.escapeHtml(ad.tag.replace(/\s*horas/i, ''))}${/horas/i.test(ad.tag) ? '<small>HORAS</small>' : ''}</span>`
        : '';

      brandHtml = `
        <div class="sponsor-brand-row">
          <div class="sponsor-brand">
            <span class="sb-line1">${this.escapeHtml(linha1)}</span>
            ${linha2 ? `<span class="sb-line2">${this.escapeHtml(linha2)}</span>` : ''}
          </div>
          ${badgeHtml}
        </div>`;
    } else {
      const logoHtml = this.hasValue(ad.logoUrl)
        ? `<div class="sponsor-logo-wrap"><img class="sponsor-logo" src="${this.escapeHtml(ad.logoUrl)}" alt="${this.escapeHtml(ad.nome)}" loading="eager" onerror="this.parentElement.remove()"></div>`
        : '';
      const iconHtml = !this.hasValue(ad.logoUrl) && this.hasValue(ad.icone)
        ? `<span aria-hidden="true">${this.escapeHtml(ad.icone)}</span>`
        : '';
      const tagHtml = this.hasValue(ad.tag)
        ? `<span class="sponsor-tag-pill">${this.escapeHtml(ad.tag)}</span>`
        : '';

      brandHtml = `
        <div class="sponsor-brand-row">
          ${logoHtml}
          <div class="sponsor-brand centered">
            <span class="sponsor-brand-title">${iconHtml}<span>${this.escapeHtml(ad.nome)}</span></span>
          </div>
          ${tagHtml}
        </div>`;
    }

    // Avaliação (opcional)
    const ratingHtml = this.hasValue(ad.avaliacao)
      ? `<p class="sponsor-rating">${this.escapeHtml(ad.avaliacao)}</p>`
      : '';

    // Slogan (opcional)
    const sloganHtml = this.hasValue(ad.slogan)
      ? `<p class="sponsor-text">${this.escapeHtml(ad.slogan)}</p>`
      : '';

    // Serviços em chips (opcional)
    const servicesHtml = ad.servicos && ad.servicos.length
      ? `<div class="sponsor-services">${ad.servicos.map(s => `<span class="sponsor-service-chip">✓ ${this.escapeHtml(s)}</span>`).join('')}</div>`
      : '';

    // Botões de ação (renderiza apenas os que tiverem dado preenchido)
    const actionBtns = [];
    if (waUrl) {
      const ctaLabel = this.hasValue(ad.ctaTexto) ? ad.ctaTexto : 'Chamar no WhatsApp';
      actionBtns.push(
        `<a class="sponsor-btn sponsor-btn-wa" id="sponsorWhatsBtn" target="_blank" rel="noopener" href="${this.escapeHtml(waUrl)}">💬 ${this.escapeHtml(ctaLabel)}</a>`
      );
    }
    if (telHref) {
      actionBtns.push(
        `<a class="sponsor-btn sponsor-btn-call" id="sponsorCallBtn" href="${this.escapeHtml(telHref)}">📞 Ligar</a>`
      );
    }
    if (mapsUrl) {
      actionBtns.push(
        `<a class="sponsor-btn sponsor-btn-map" id="sponsorMapBtn" target="_blank" rel="noopener" href="${this.escapeHtml(mapsUrl)}">📍 Rota</a>`
      );
    }
    if (igInfo) {
      actionBtns.push(
        `<a class="sponsor-btn sponsor-btn-ig" id="sponsorIgBtn" target="_blank" rel="noopener" href="${this.escapeHtml(igInfo.url)}">📸 ${this.escapeHtml(igInfo.label)}</a>`
      );
    }
    const actionsHtml = actionBtns.length
      ? `<div class="sponsor-actions">${actionBtns.join('')}</div>`
      : '';

    // Horário + Endereço (renderiza somente se pelo menos um existir)
    const metaItems = [];
    if (this.hasValue(ad.horarioFuncionamento)) {
      metaItems.push(`<span class="sponsor-meta-item">🕒 ${this.escapeHtml(ad.horarioFuncionamento)}</span>`);
    }
    if (this.hasValue(ad.endereco)) {
      metaItems.push(`<span class="sponsor-meta-item">📍 ${this.escapeHtml(ad.endereco)}</span>`);
    }
    const metaHtml = metaItems.length
      ? `<div class="sponsor-meta">${metaItems.join('')}</div>`
      : '';

    // Controles de rodízio (somente quando >= 2 anunciantes ativos)
    let rotationHtml = '';
    if (total > 1) {
      const dots = this.displayedAds.map((item, i) => `
        <button type="button" class="sponsor-rot-dot ${i === idx ? 'active' : ''}"
          aria-label="Ver anunciante ${this.escapeHtml(item.nome)}"
          onclick="window.app.goToSponsor(${i})"></button>
      `).join('');

      rotationHtml = `
        <div class="sponsor-rotation" aria-label="Rodízio de anunciantes">
          <button type="button" class="sponsor-rot-arrow" aria-label="Anunciante anterior" onclick="window.app.stepSponsor(-1)">‹</button>
          <div class="sponsor-rot-dots">${dots}</div>
          <button type="button" class="sponsor-rot-arrow" aria-label="Próximo anunciante" onclick="window.app.stepSponsor(1)">›</button>
          <span class="sponsor-rot-count">${idx + 1}/${total}</span>
        </div>`;
    }

    const html = `
      <div class="sponsor-hero-inner ${animate ? 'is-switching' : ''}" data-sponsor-slug="${this.escapeHtml(ad.slug)}">
        <div class="sponsor-top-bar">
          <span class="sponsor-kicker">${kickerParts.join(' · ')}</span>
          ${this.renderDemoBadgeHtml()}
        </div>
        ${brandHtml}
        ${ratingHtml}
        ${sloganHtml}
        ${servicesHtml}
        ${actionsHtml}
        ${metaHtml}
        ${rotationHtml}
      </div>`;

    hero.className = `sponsor-hero ${themeClass}`;
    hero.hidden = false;
    hero.innerHTML = html;

    if (animate) {
      requestAnimationFrame(() => {
        const inner = hero.querySelector('.sponsor-hero-inner');
        if (inner) inner.classList.remove('is-switching');
      });
    }

    // Pausa o rodízio ao passar o mouse / tocar no banner para evitar troca acidental
    if (!this.sponsorHoverBound) {
      this.sponsorHoverBound = true;
      hero.addEventListener('mouseenter', () => { this.rotationPaused = true; });
      hero.addEventListener('mouseleave', () => { this.rotationPaused = false; });
      hero.addEventListener('touchstart', () => { this.rotationPaused = true; }, { passive: true });
      hero.addEventListener('touchend', () => { this.rotationPaused = false; }, { passive: true });
    }
  }

  renderSponsorSticky() {
    const bar = document.getElementById('sponsorSticky');
    if (!bar) return;

    if (!this.displayedAds.length) {
      bar.hidden = true;
      bar.classList.remove('visible');
      document.body.classList.remove('has-sponsor-sticky');
      return;
    }

    const total = this.displayedAds.length;
    const idx = ((this.currentSponsorIndex % total) + total) % total;
    const ad = this.displayedAds[idx];
    const themeClass = this.getThemeClass(ad);

    const waUrl = this.buildWhatsAppUrl(ad.whatsapp, ad.mensagemWhatsapp);
    const igInfo = this.buildInstagramInfo(ad.instagram);
    const primaryHref = waUrl || ad.googleMapsUrl || (igInfo ? igInfo.url : '') || '#adsSection';
    const isExternal = /^https?:\/\//i.test(primaryHref);

    bar.href = primaryHref;
    if (isExternal) {
      bar.target = '_blank';
      bar.rel = 'noopener';
    } else {
      bar.removeAttribute('target');
      bar.removeAttribute('rel');
    }

    const logoHtml = this.hasValue(ad.logoUrl)
      ? `<img class="ss-logo" src="${this.escapeHtml(ad.logoUrl)}" alt="" onerror="this.remove()">`
      : '';

    let brandLabel = '';
    if (themeClass === 'theme-enigma') {
      const palavras = ad.nome.split(/\s+/);
      const p1 = palavras[0] ? palavras[0].toUpperCase() : ad.nome;
      const p2 = palavras.slice(1).join(' ');
      brandLabel = `<b>${this.escapeHtml(p1)}</b>${p2 ? ` <i>${this.escapeHtml(p2)}</i>` : ''}`;
    } else {
      const iconPrefix = !this.hasValue(ad.logoUrl) && this.hasValue(ad.icone) ? `${this.escapeHtml(ad.icone)} ` : '';
      brandLabel = `${iconPrefix}<b>${this.escapeHtml(ad.nome)}</b>`;
    }

    const subText = this.hasValue(ad.categoria)
      ? `<span class="ss-sub">· ${this.escapeHtml(ad.categoria)}</span>`
      : '';

    const demoPill = this.isPreviewMode ? `<span class="ss-demo-pill">DEMO</span>` : '';

    let ctaLabel = '💬 Chamar';
    if (waUrl) {
      ctaLabel = this.hasValue(ad.ctaTexto) && ad.ctaTexto.length <= 20
        ? `💬 ${ad.ctaTexto}`
        : '💬 WhatsApp';
    } else if (ad.googleMapsUrl) {
      ctaLabel = '📍 Ver Rota';
    } else if (igInfo) {
      ctaLabel = '📸 Instagram';
    } else {
      ctaLabel = 'Ver Detalhes';
    }

    const wasVisible = bar.classList.contains('visible');
    bar.className = `sponsor-sticky ${themeClass}${wasVisible ? ' visible' : ''}`;
    bar.hidden = false;
    bar.innerHTML = `
      <span class="ss-left">
        ${logoHtml}
        <span class="ss-brand">${brandLabel}${subText}</span>
        ${demoPill}
      </span>
      <span class="ss-cta">${this.escapeHtml(ctaLabel)}</span>
    `;
    document.body.classList.add('has-sponsor-sticky');
  }

  setupSponsorStickyObserver() {
    if (this.sponsorObserver) {
      this.sponsorObserver.disconnect();
      this.sponsorObserver = null;
    }

    const hero = document.getElementById('sponsorHero');
    const bar = document.getElementById('sponsorSticky');
    if (!hero || !bar || !this.displayedAds.length) return;

    if (!('IntersectionObserver' in window)) {
      bar.classList.add('visible');
      return;
    }

    this.sponsorObserver = new IntersectionObserver(([entry]) => {
      bar.classList.toggle('visible', !entry.isIntersecting);
    });
    this.sponsorObserver.observe(hero);
  }

  setupSponsorRotation() {
    if (this.rotationTimer) {
      clearInterval(this.rotationTimer);
      this.rotationTimer = null;
    }

    if (this.displayedAds.length <= 1) return;

    const intervalMs = ((this.adsCatalog && this.adsCatalog.rodizioSegundos) || 8) * 1000;
    this.rotationTimer = setInterval(() => {
      if (this.rotationPaused || document.hidden) return;
      this.stepSponsor(1);
    }, intervalMs);
  }

  stepSponsor(delta) {
    if (this.displayedAds.length <= 1) return;
    const total = this.displayedAds.length;
    this.currentSponsorIndex = (this.currentSponsorIndex + delta + total) % total;
    this.renderSponsorHero(true);
    this.renderSponsorSticky();
  }

  goToSponsor(index) {
    if (this.displayedAds.length <= 1) return;
    this.currentSponsorIndex = index;
    this.renderSponsorHero(true);
    this.renderSponsorSticky();
    this.setupSponsorRotation();
  }

  // Renderiza Cards Patrocinados na Seção de Espaço Publicitário
  renderAds() {
    const container = document.getElementById('adsGridContainer');
    if (!container) return;

    if (!this.displayedAds.length) {
      container.classList.remove('single-ad');
      container.innerHTML = `
        <div class="ads-empty-card">
          <h3>Espaço disponível para sua empresa</h3>
          <p>Destaque sua oficina, moto peças, chaveiro ou serviço automotivo para motoristas e motociclistas da região.</p>
        </div>`;
      return;
    }

    container.classList.toggle('single-ad', this.displayedAds.length === 1);
    container.innerHTML = this.displayedAds.map(ad => this.renderAdCardHtml(ad)).join('');
  }

  renderAdCardHtml(ad) {
    const waUrl = this.buildWhatsAppUrl(ad.whatsapp, ad.mensagemWhatsapp);
    const igInfo = this.buildInstagramInfo(ad.instagram);
    const telHref = this.hasValue(ad.telefoneFixo) ? this.sanitizeUrl(`tel:${ad.telefoneFixo}`) : '';
    const mapsUrl = ad.googleMapsUrl;
    const demoBadge = this.renderDemoBadgeHtml();

    // Card com identidade visual exclusiva do Chaveiro Enigma (preservada e dinâmica)
    if (ad.tema === 'enigma') {
      const palavras = ad.nome.split(/\s+/);
      const linha1 = palavras[0] ? palavras[0].toUpperCase() : ad.nome.toUpperCase();
      const linha2 = palavras.slice(1).join(' ');
      const badgeHtml = this.hasValue(ad.tag)
        ? `<span class="enigma-badge">${this.escapeHtml(ad.tag.replace(/\s*horas/i, ''))}${/horas/i.test(ad.tag) ? '<small>HORAS</small>' : ''}</span>`
        : '';

      const infoLinhas = [];
      if (this.hasValue(ad.horarioFuncionamento)) {
        infoLinhas.push(`<span>🕒 ${this.escapeHtml(ad.horarioFuncionamento)}</span>`);
      }
      if (telHref && this.hasValue(ad.telefoneFixoTexto)) {
        infoLinhas.push(`<a href="${this.escapeHtml(telHref)}">📞 ${this.escapeHtml(ad.telefoneFixoTexto)}</a>`);
      }
      if (this.hasValue(ad.endereco)) {
        if (mapsUrl) {
          infoLinhas.push(`<a href="${this.escapeHtml(mapsUrl)}" target="_blank" rel="noopener">📍 ${this.escapeHtml(ad.endereco)} · Ver rota</a>`);
        } else {
          infoLinhas.push(`<span>📍 ${this.escapeHtml(ad.endereco)}</span>`);
        }
      } else if (mapsUrl) {
        infoLinhas.push(`<a href="${this.escapeHtml(mapsUrl)}" target="_blank" rel="noopener">📍 Ver localização no Google Maps</a>`);
      }
      if (igInfo) {
        infoLinhas.push(`<a href="${this.escapeHtml(igInfo.url)}" target="_blank" rel="noopener">📸 Instagram ${this.escapeHtml(igInfo.label)}</a>`);
      }

      const ctaHtml = waUrl
        ? `<a class="enigma-cta" href="${this.escapeHtml(waUrl)}" target="_blank" rel="noopener">💬 ${this.escapeHtml(ad.ctaTexto || 'Chamar no WhatsApp')}</a>`
        : '';

      return `
      <article class="ad-card ad-enigma" id="ad-${this.escapeHtml(ad.slug)}">
        <div class="enigma-head">
          <div class="enigma-brand">
            ${this.hasValue(ad.logoUrl)
              ? `<img class="ad-card-logo" src="${this.escapeHtml(ad.logoUrl)}" alt="${this.escapeHtml(ad.nome)}" onerror="this.remove()">`
              : `<span class="enigma-line1">${this.escapeHtml(linha1)}</span>${linha2 ? `<span class="enigma-line2">${this.escapeHtml(linha2)}</span>` : ''}`}
          </div>
          ${badgeHtml}
        </div>
        <div class="enigma-body">
          ${demoBadge ? `<div style="margin-bottom: 10px;">${demoBadge}</div>` : ''}
          ${this.hasValue(ad.slogan) ? `<p class="enigma-title">${this.escapeHtml(ad.slogan)}</p>` : ''}
          ${this.hasValue(ad.avaliacao) ? `<p class="enigma-rating">${this.escapeHtml(ad.avaliacao)}</p>` : ''}
          ${ad.servicos.length ? `<ul class="enigma-list">${ad.servicos.map(s => `<li>${this.escapeHtml(s)}</li>`).join('')}</ul>` : ''}
          ${infoLinhas.length ? `<div class="enigma-info">${infoLinhas.join('')}</div>` : ''}
        </div>
        ${ctaHtml}
      </article>`;
    }

    // Card Dinâmico Padrão / Motociclista (oculta qualquer campo opcional vazio)
    const motoClass = ad.tema === 'moto' ? ' ad-card-moto' : '';
    const logoHtml = this.hasValue(ad.logoUrl)
      ? `<div class="ad-card-logo-wrap"><img class="ad-card-logo" src="${this.escapeHtml(ad.logoUrl)}" alt="${this.escapeHtml(ad.nome)}" loading="lazy" onerror="this.parentElement.remove()"></div>`
      : '';

    const catTagHtml = (this.hasValue(ad.categoria) || this.hasValue(ad.icone))
      ? `<div class="ad-tag">${this.hasValue(ad.icone) ? `<span>${this.escapeHtml(ad.icone)}</span>` : ''}${this.hasValue(ad.categoria) ? `<span>${this.escapeHtml(ad.categoria)}</span>` : ''}</div>`
      : '';

    const rightPills = [];
    if (this.hasValue(ad.tag)) {
      rightPills.push(`<span class="ad-card-tag-pill">${this.escapeHtml(ad.tag)}</span>`);
    }
    if (demoBadge) {
      rightPills.push(demoBadge);
    }

    const headerRow = (catTagHtml || rightPills.length)
      ? `<div class="ad-card-header-row">${catTagHtml}<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">${rightPills.join('')}</div></div>`
      : '';

    const ratingHtml = this.hasValue(ad.avaliacao)
      ? `<div class="ad-card-rating">${this.escapeHtml(ad.avaliacao)}</div>`
      : '';

    const sloganHtml = this.hasValue(ad.slogan)
      ? `<p class="ad-desc">${this.escapeHtml(ad.slogan)}</p>`
      : '';

    const servicesHtml = ad.servicos.length
      ? `<ul class="ad-card-services">${ad.servicos.map(s => `<li>${this.escapeHtml(s)}</li>`).join('')}</ul>`
      : '';

    const metaRows = [];
    if (this.hasValue(ad.horarioFuncionamento)) {
      metaRows.push(`<div class="ad-card-meta-item"><span>🕒</span><span>${this.escapeHtml(ad.horarioFuncionamento)}</span></div>`);
    }
    if (this.hasValue(ad.endereco)) {
      const addrContent = mapsUrl
        ? `<a class="ad-card-meta-link" href="${this.escapeHtml(mapsUrl)}" target="_blank" rel="noopener">${this.escapeHtml(ad.endereco)} · Ver rota</a>`
        : `<span>${this.escapeHtml(ad.endereco)}</span>`;
      metaRows.push(`<div class="ad-card-meta-item"><span>📍</span>${addrContent}</div>`);
    }
    if (telHref && this.hasValue(ad.telefoneFixoTexto)) {
      metaRows.push(`<div class="ad-card-meta-item"><span>📞</span><a class="ad-card-meta-link" href="${this.escapeHtml(telHref)}">${this.escapeHtml(ad.telefoneFixoTexto)}</a></div>`);
    }
    const metaHtml = metaRows.length
      ? `<div class="ad-card-meta">${metaRows.join('')}</div>`
      : '';

    const cardActions = [];
    if (waUrl) {
      cardActions.push(
        `<a class="ad-cta-btn ad-cta-btn-wa" href="${this.escapeHtml(waUrl)}" target="_blank" rel="noopener"><span>💬 ${this.escapeHtml(ad.ctaTexto || 'Chamar no WhatsApp')}</span> ➔</a>`
      );
    }
    if (mapsUrl) {
      cardActions.push(
        `<a class="ad-card-secondary-btn" href="${this.escapeHtml(mapsUrl)}" target="_blank" rel="noopener">📍 Rota</a>`
      );
    }
    if (igInfo) {
      cardActions.push(
        `<a class="ad-card-secondary-btn" href="${this.escapeHtml(igInfo.url)}" target="_blank" rel="noopener">📸 ${this.escapeHtml(igInfo.label)}</a>`
      );
    }
    const actionsHtml = cardActions.length
      ? `<div class="ad-card-actions">${cardActions.join('')}</div>`
      : '';

    return `
      <article class="ad-card${motoClass}" id="ad-${this.escapeHtml(ad.slug)}">
        <div class="ad-card-top">
          ${headerRow}
          ${logoHtml}
          <h3 class="ad-title">${this.escapeHtml(ad.nome)}</h3>
          ${ratingHtml}
          ${sloganHtml}
          ${servicesHtml}
          ${metaHtml}
        </div>
        ${actionsHtml}
      </article>`;
  }

  triggerAdClick(tel, encodedMsg) {
    const clean = this.cleanPhoneDigits(tel);
    if (!clean) return;
    window.open(`https://wa.me/${clean}?text=${encodedMsg || ''}`, '_blank');
  }

  escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  showToast(message, type = 'info') {
    const container = document.getElementById('toastContainer');
    if (!container) return;

    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    
    let icon = 'ℹ️';
    if (type === 'success') icon = '✅';
    if (type === 'error') icon = '⚠️';

    toast.innerHTML = `<span>${icon}</span> <span>${message}</span>`;
    container.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(10px)';
      toast.style.transition = '0.3s ease-out';
      setTimeout(() => toast.remove(), 300);
    }, 4000);
  }
}

// Inicializa a aplicação
window.addEventListener('DOMContentLoaded', () => {
  window.app = new PlacaApp();
});
