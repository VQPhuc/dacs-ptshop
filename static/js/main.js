(function () {
  function formatMoney(value) {
    try {
      return Number(value || 0).toLocaleString('vi-VN') + ' VNĐ';
    } catch (e) {
      return String(value || 0) + ' VNĐ';
    }
  }

  function removeVietnameseTones(str) {
    str = str.replace(/à|á|ạ|ả|ã|â|ầ|ấ|ậ|ẩ|ẫ|ă|ằ|ắ|ặ|ẳ|ẵ/g,"a"); 
    str = str.replace(/è|é|ẹ|ẻ|ẽ|ê|ề|ế|ệ|ể|ễ/g,"e"); 
    str = str.replace(/ì|í|ị|ỉ|ĩ/g,"i"); 
    str = str.replace(/ò|ó|ọ|ỏ|õ|ô|ồ|ố|ộ|ổ|ỗ|ơ|ờ|ớ|ợ|ở|ỡ/g,"o"); 
    str = str.replace(/ù|ú|ụ|ủ|ũ|ư|ừ|ứ|ự|ử|ữ/g,"u"); 
    str = str.replace(/ỳ|ý|ỵ|ỷ|ỹ/g,"y"); 
    str = str.replace(/đ/g,"d");
    str = str.replace(/À|Á|Ạ|Ả|Ã|Â|Ầ|Ấ|Ậ|Ẩ|Ẫ|Ă|Ằ|Ắ|Ặ|Ẳ|Ẵ/g, "A");
    str = str.replace(/È|É|Ẹ|Ẻ|Ẽ|Ê|Ề|Ế|Ệ|Ể|Ễ/g, "E");
    str = str.replace(/Ì|Í|Ị|Ỉ|Ĩ/g, "I");
    str = str.replace(/Ò|Ó|Ọ|Ỏ|Õ|Ô|Ồ|Ố|Ộ|Ổ|Ỗ|Ơ|Ờ|Ớ|Ợ|Ở|Ỡ/g, "O");
    str = str.replace(/Ù|Ú|Ụ|Ủ|Ũ|Ư|Ừ|Ứ|Ự|Ử|Ữ/g, "U");
    str = str.replace(/Ỳ|Ý|Ỵ|Ỷ|Ỹ/g, "Y");
    str = str.replace(/Đ/g, "D");
    return str;
  }

  function updateCartCount() {
    var cartCountEl = document.getElementById('cartCount');
    if (!cartCountEl) return;
    fetch('/cart/api')
      .then(res => res.json())
      .then(data => {
        if (!data.error) {
          var total = data.items.reduce((sum, item) => sum + item.quantity, 0);
          cartCountEl.textContent = String(total);
        } else {
          cartCountEl.textContent = "0";
        }
      })
      .catch(e => console.error(e));
  }

  function addToCart(id, title, size, qty) {
    fetch('/cart/api/add', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ id_str: id, size: size, qty: parseInt(qty, 10) || 1 })
    })
    .then(res => res.json())
    .then(data => {
      if (data.error) {
        alert(data.error);
        if (data.error.includes('đăng nhập')) {
          window.location.href = '/login';
        }
      } else {
        alert('Đã thêm sản phẩm vào giỏ hàng!');
        updateCartCount();
      }
    })
    .catch(e => console.error(e));
  }

  function showCart() {
    var container = document.getElementById('cartItemsContainer');
    if (!container) return;
    container.innerHTML = '<div class="text-center py-4">Đang tải...</div>';

    fetch('/cart/api')
      .then(res => res.json())
      .then(data => {
        if (data.error) {
          container.innerHTML = '<div class="text-center text-muted py-4">Vui lòng đăng nhập để xem giỏ hàng</div>';
          return;
        }

        container.innerHTML = '';
        if (data.items.length === 0) {
          container.innerHTML = '<div class="text-center text-muted py-4">Giỏ hàng trống</div>';
          return;
        }

        data.items.forEach(function (item) {
          var row = document.createElement('div');
          row.className = 'd-flex align-items-center gap-3 p-2 border rounded mb-2';

          var checkbox = document.createElement('input');
          checkbox.type = 'checkbox';
          checkbox.className = 'select-item form-check-input mt-0';
          checkbox.dataset.cartItemId = item.cart_item_id;
          checkbox.dataset.priceRaw = item.price_raw;
          checkbox.dataset.qty = item.quantity;
          checkbox.addEventListener('change', recalcTotal);

          var img = document.createElement('img');
          img.src = '/static/img/' + item.image;
          img.style.width = '60px';
          img.style.height = '60px';
          img.style.objectFit = 'cover';
          img.className = 'rounded border';

          var text = document.createElement('div');
          text.className = 'flex-grow-1';
          var sizeHTML = item.size ? '<div class="text-secondary small fw-medium">Size: ' + item.size + '</div>' : '';
          text.innerHTML = '<div class="fw-bold mb-1">' + item.name + '</div>' + sizeHTML + 
                           '<div class="text-danger fw-semibold">' + formatMoney(item.price_raw) + '</div>';

          var qtyControl = document.createElement('div');
          qtyControl.className = 'd-flex align-items-center gap-2';
          
          var btnMinus = document.createElement('button');
          btnMinus.className = 'btn btn-sm btn-outline-secondary';
          btnMinus.textContent = '-';
          btnMinus.onclick = function() {
            updateCartQty(item.cart_item_id, item.quantity - 1);
          };

          var qtyDisplay = document.createElement('span');
          qtyDisplay.className = 'fw-bold qty-display-raw';
          qtyDisplay.style.minWidth = '20px';
          qtyDisplay.style.textAlign = 'center';
          qtyDisplay.textContent = item.quantity;

          var btnPlus = document.createElement('button');
          btnPlus.className = 'btn btn-sm btn-outline-secondary';
          btnPlus.textContent = '+';
          btnPlus.onclick = function() {
            updateCartQty(item.cart_item_id, item.quantity + 1);
          };

          qtyControl.appendChild(btnMinus);
          qtyControl.appendChild(qtyDisplay);
          qtyControl.appendChild(btnPlus);

          row.appendChild(checkbox);
          row.appendChild(img);
          row.appendChild(text);
          row.appendChild(qtyControl);
          container.appendChild(row);
        });

        var totalEl = document.createElement('div');
        totalEl.className = 'd-flex justify-content-between align-items-center mt-3 pt-3 border-top';
        totalEl.innerHTML = '<span class="fw-bold fs-5">Tổng tiền tạm tính:</span> <span class="fw-bold text-danger fs-4" id="cartTotalVal">0 VNĐ</span>';
        container.appendChild(totalEl);

        function recalcTotal() {
          var sum = 0;
          container.querySelectorAll('.select-item:checked').forEach(function(cb) {
            var price = parseInt(cb.dataset.priceRaw) || 0;
            var qty = parseInt(cb.dataset.qty) || 0;
            sum += qty * price;
          });
          var totalSpan = document.getElementById('cartTotalVal');
          if (totalSpan) totalSpan.textContent = formatMoney(sum);
        }
        
        // Restore cart selections if any
        if (window.savedCartSelections && window.savedCartSelections.length > 0) {
            container.querySelectorAll('.select-item').forEach(cb => {
                if (window.savedCartSelections.includes(cb.dataset.cartItemId)) {
                    cb.checked = true;
                }
            });
            window.savedCartSelections = null;
        }
        
        recalcTotal();
        
        // Also check if any selection exists to enable the delete button initially
        var initialHasChecked = !!container.querySelector('.select-item:checked');
        var initDBtn = document.getElementById('deleteSelectedBtn');
        if (initDBtn) initDBtn.disabled = !initialHasChecked;

        var actions = document.createElement('div');
        actions.className = 'd-flex gap-2 mt-3';

        var deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn btn-outline-danger flex-grow-1';
        deleteBtn.disabled = true;
        deleteBtn.textContent = 'Xóa đã chọn';
        deleteBtn.id = 'deleteSelectedBtn';

        deleteBtn.addEventListener('click', function () {
          var selectedIds = Array.from(container.querySelectorAll('.select-item:checked')).map(function (cb) {
            return cb.dataset.cartItemId;
          });
          if (!selectedIds.length) return;

          fetch('/cart/api/delete', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ cart_item_ids: selectedIds })
          }).then(() => {
            updateCartCount();
            showCart();
          });
        });

        var checkoutBtn = document.createElement('button');
        checkoutBtn.className = 'btn btn-primary flex-grow-1 text-white fw-bold';
        checkoutBtn.textContent = 'Thanh toán';
        checkoutBtn.addEventListener('click', function () {
          var selectedIds = Array.from(container.querySelectorAll('.select-item:checked')).map(function (cb) {
            return cb.dataset.cartItemId;
          });
          if (!selectedIds.length) {
              alert('Vui lòng chọn ít nhất 1 sản phẩm để thanh toán!');
              return;
          }
          window.location.href = '/checkout?ids=' + selectedIds.join(',');
        });

        actions.appendChild(deleteBtn);
        actions.appendChild(checkoutBtn);
        container.appendChild(actions);

        container.addEventListener('change', function (e) {
          if (!e.target.classList.contains('select-item')) return;
          var hasChecked = !!container.querySelector('.select-item:checked');
          var dBtn = document.getElementById('deleteSelectedBtn');
          if (dBtn) dBtn.disabled = !hasChecked;
          recalcTotal();
        });

      })
      .catch(e => {
        container.innerHTML = '<div class="text-danger text-center py-3">Lỗi khi tải giỏ hàng</div>';
        console.error(e);
      });
  }

  function updateCartQty(cartItemId, newQty) {
    if (newQty < 0) newQty = 0;
    
    // Save selected checkbox state before refreshing cart
    var container = document.getElementById('cartItemsContainer');
    if (container) {
        var selectedIds = Array.from(container.querySelectorAll('.select-item:checked')).map(cb => cb.dataset.cartItemId);
        window.savedCartSelections = selectedIds;
    }
    
    fetch('/cart/api/update', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ cart_item_id: cartItemId, qty: newQty })
    }).then(() => {
      updateCartCount();
      showCart();
    });
  }

  function openCartModal(e) {
    if (e) e.preventDefault();
    showCart();
    var modalEl = document.getElementById('cartModal');
    if (!modalEl || typeof bootstrap === 'undefined') return;
    var modalInstance = bootstrap.Modal.getInstance(modalEl);
    if (!modalInstance) {
      modalInstance = new bootstrap.Modal(modalEl);
    }
    modalInstance.show();
  }

  function bindCartIcon() {
    var cartIcon = document.getElementById('cartIcon');
    if (!cartIcon) return;
    cartIcon.addEventListener('click', openCartModal);
  }

  function buildDetailUrl(productId) {
    var urlTemplate = window.APP_URLS && window.APP_URLS.detailTemplate;
    if (urlTemplate) {
      return urlTemplate.replace('__ID__', encodeURIComponent(productId));
    }
    return '/detail/' + encodeURIComponent(productId);
  }

  function updateSearchResults() {
    var searchInput = document.getElementById('searchInput');
    var resultsContainer = document.getElementById('searchResults');
    if (!searchInput || !resultsContainer) return;

    var query = removeVietnameseTones((searchInput.value || '').toLowerCase().trim());
    var source = (window.PRODUCTS_DATA || []).filter(function (p) {
      return removeVietnameseTones((p.name || '').toLowerCase()).indexOf(query) >= 0;
    });

    resultsContainer.innerHTML = '';

    if (!query || source.length === 0) {
      resultsContainer.style.display = 'none';
      return;
    }

    source.forEach(function (p) {
      var a = document.createElement('a');
      a.className = 'list-group-item list-group-item-action';
      a.href = buildDetailUrl(p.id);
      a.textContent = p.name;
      resultsContainer.appendChild(a);
    });

    resultsContainer.style.display = 'block';
  }

  function toNumber(value) {
    var n = Number(value);
    return Number.isFinite(n) ? n : 0;
  }

  function applyFilters() {
    var productItems = Array.from(document.querySelectorAll('.product-item'));
    if (!productItems.length) return;

    var activeCat = document.querySelector('#categoryList .list-group-item.active');
    var category = activeCat ? activeCat.getAttribute('data-category') : 'all';

    var searchInput = document.getElementById('searchInput');
    var query = searchInput ? removeVietnameseTones((searchInput.value || '').toLowerCase().trim()) : '';

    var minPrice = toNumber(document.getElementById('minPrice') && document.getElementById('minPrice').value);
    var maxPriceRaw = toNumber(document.getElementById('maxPrice') && document.getElementById('maxPrice').value);
    var maxPrice = maxPriceRaw > 0 ? maxPriceRaw : Number.MAX_SAFE_INTEGER;

    var sizeSelect = document.getElementById('sizeSelect');
    var selectedSize = sizeSelect ? sizeSelect.value : 'all';

    var genderSelect = document.getElementById('genderSelect');
    var selectedGender = genderSelect ? genderSelect.value : 'all';

    var saleCheck = document.getElementById('saleCheck');
    var onlySale = saleCheck ? saleCheck.checked : false;

    productItems.forEach(function (item) {
      var itemCategory = item.getAttribute('data-category') || '';
      var itemSizes = (item.getAttribute('data-sizes') || '').toUpperCase();
      var itemGender = item.getAttribute('data-gender') || 'Cả 2';
      var itemSale = item.getAttribute('data-sale') === 'true' || item.getAttribute('data-sale') === 'True';
      var itemPrice = toNumber(item.getAttribute('data-price'));
      var title = removeVietnameseTones(((item.querySelector('.card-title') || {}).textContent || '').toLowerCase());

      var okCategory = category === 'all' || category === itemCategory;
      var okSearch = title.indexOf(query) >= 0;
      var okPrice = itemPrice >= minPrice && itemPrice <= maxPrice;
      
      var okSize = true;
      if (selectedSize !== 'all') {
        okSize = itemSizes.split(',').map(s => s.trim()).includes(selectedSize.toUpperCase());
        if (!itemSizes) okSize = false;
      }

      var okGender = selectedGender === 'all' || itemGender.toLowerCase() === selectedGender.toLowerCase() || itemGender === 'Cả 2';
      var okSale = !onlySale || itemSale;

      item.style.display = okCategory && okSearch && okPrice && okSize && okGender && okSale ? '' : 'none';
    });

    var sortSelect = document.getElementById('sortSelect');
    var grid = document.getElementById('productGrid');
    if (!sortSelect || !grid) return;

    var visibleItems = productItems.filter(function (item) {
      return item.style.display !== 'none';
    });

    visibleItems.sort(function (a, b) {
      var aPrice = toNumber(a.getAttribute('data-price'));
      var bPrice = toNumber(b.getAttribute('data-price'));
      var aName = ((a.querySelector('.card-title') || {}).textContent || '').trim();
      var bName = ((b.querySelector('.card-title') || {}).textContent || '').trim();

      switch (sortSelect.value) {
        case 'price-asc':
          return aPrice - bPrice;
        case 'price-desc':
          return bPrice - aPrice;
        case 'name-asc':
          return aName.localeCompare(bName, 'vi');
        case 'name-desc':
          return bName.localeCompare(aName, 'vi');
        default:
          return toNumber(a.getAttribute('data-index')) - toNumber(b.getAttribute('data-index'));
      }
    });

    visibleItems.forEach(function (item) {
      grid.appendChild(item);
    });
  }

  function bindCategoryFilter() {
    var categoryItems = document.querySelectorAll('#categoryList .list-group-item');
    if (!categoryItems.length) return;

    categoryItems.forEach(function (item) {
      item.addEventListener('click', function (e) {
        e.preventDefault();
        categoryItems.forEach(function (x) {
          x.classList.remove('active');
        });
        item.classList.add('active');
        applyFilters();
      });
    });
  }

  function bindSearch() {
    var searchInput = document.getElementById('searchInput');
    var searchContainer = document.getElementById('searchContainer');
    var searchResults = document.getElementById('searchResults');

    if (!searchInput || !searchContainer || !searchResults) return;

    searchInput.addEventListener('input', function () {
      updateSearchResults();
      applyFilters();
    });

    document.addEventListener('click', function (e) {
      if (!searchContainer.contains(e.target)) {
        searchResults.style.display = 'none';
      }
    });
  }

  function bindPriceAndSort() {
    var applyBtn = document.getElementById('applyPriceFilter');
    var resetBtn = document.getElementById('resetPriceFilter');
    var sortSelect = document.getElementById('sortSelect');

    if (applyBtn) {
      applyBtn.addEventListener('click', applyFilters);
    }

    if (resetBtn) {
      resetBtn.addEventListener('click', function () {
        var min = document.getElementById('minPrice');
        var max = document.getElementById('maxPrice');
        if (min) min.value = '';
        if (max) max.value = '';
        applyFilters();
      });
    }

    if (sortSelect) {
      sortSelect.addEventListener('change', applyFilters);
    }

    var sizeSelect = document.getElementById('sizeSelect');
    if (sizeSelect) sizeSelect.addEventListener('change', applyFilters);
    
    var genderSelect = document.getElementById('genderSelect');
    if (genderSelect) genderSelect.addEventListener('change', applyFilters);
    
    var saleCheck = document.getElementById('saleCheck');
    if (saleCheck) saleCheck.addEventListener('change', applyFilters);
  }

  function bindProductCards() {
    var buttons = document.querySelectorAll('.product-item .btn-primary');
    if (!buttons.length) return;

    buttons.forEach(function (button) {
      button.addEventListener('click', function () {
        var card = button.closest('.product-item');
        if (!card) return;

        var id = card.getAttribute('data-id') || '';
        var title = ((card.querySelector('.card-title') || {}).textContent || '').trim();
        var sizeSelect = card.querySelector('.size-select');
        var qtyInput = card.querySelector('.qty-input');

        var size = sizeSelect ? sizeSelect.value : '';
        if (sizeSelect && sizeSelect.options.length > 1 && size === '') {
            alert('Vui lòng chọn Kích cỡ (Size) trước khi thêm vào giỏ!');
            sizeSelect.focus();
            return;
        }
        var qty = qtyInput ? qtyInput.value : 1;

        addToCart(id, title, size, qty);
      });
    });
  }

  function bindDetailControls() {
    var qtyInput = document.getElementById('qtyInput');
    var qtyPlus = document.getElementById('qtyPlus');
    var qtyMinus = document.getElementById('qtyMinus');
    var sizeOptions = document.getElementById('sizeOptions');
    var addBtn = document.getElementById('addToCartBtn');

    if (qtyInput && qtyPlus) {
      qtyPlus.addEventListener('click', function () {
        qtyInput.value = String((parseInt(qtyInput.value, 10) || 1) + 1);
      });
    }

    if (qtyInput && qtyMinus) {
      qtyMinus.addEventListener('click', function () {
        var v = parseInt(qtyInput.value, 10) || 1;
        qtyInput.value = String(v > 1 ? v - 1 : 1);
      });
    }

    if (sizeOptions) {
      sizeOptions.addEventListener('click', function (e) {
        if (e.target.tagName !== 'BUTTON') return;
        Array.from(sizeOptions.querySelectorAll('button')).forEach(function (btn) {
          btn.classList.remove('active');
        });
        e.target.classList.add('active');
      });
    }

    if (addBtn) {
      addBtn.addEventListener('click', function () {
        var id = addBtn.getAttribute('data-id') || '';
        var title = addBtn.getAttribute('data-title') || '';
        var activeSize = sizeOptions && sizeOptions.querySelector('button.active');
        var size = activeSize ? activeSize.textContent.trim() : '';
        if (sizeOptions && size === '' && sizeOptions.querySelectorAll('button').length > 0) {
            alert('Vui lòng chọn Kích cỡ (Size) trước khi thêm vào giỏ!');
            return;
        }
        var qty = qtyInput ? qtyInput.value : 1;

        addToCart(id, title, size, qty);
      });
    }
  }

  function initializeDataIndex() {
    var productItems = Array.from(document.querySelectorAll('.product-item'));
    productItems.forEach(function(item, index) {
      item.setAttribute('data-index', index);
    });
  }

  function initSaleCountdown() {
    setInterval(function() {
        var els = document.querySelectorAll('[data-sale-end]');
        var now = new Date().getTime();
        els.forEach(function(el) {
            var endTimeStr = el.getAttribute('data-sale-end');
            if (!endTimeStr || endTimeStr === 'None') return;
            var endTime = new Date(endTimeStr).getTime();
            var distance = endTime - now;
            
            var badgeArea = el.closest('.position-relative');
            var defaultBadge = badgeArea ? badgeArea.querySelector('.bg-danger.text-uppercase') : null;
            
            if (distance < 0) {
                el.classList.remove('d-block');
                el.style.setProperty('display', 'none', 'important');
                if(defaultBadge) {
                    defaultBadge.classList.remove('d-block', 'd-inline-block');
                    defaultBadge.style.setProperty('display', 'none', 'important');
                }
            } else {
                el.style.display = 'inline-block';
                var d = Math.floor(distance / (1000 * 60 * 60 * 24));
                var h = Math.floor((distance % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60));
                var m = Math.floor((distance % (1000 * 60 * 60)) / (1000 * 60));
                var s = Math.floor((distance % (1000 * 60)) / 1000);
                el.innerHTML = '<i class="far fa-clock"></i> ' + d + 'd ' + h + 'h ' + m + 'm ' + s + 's';
            }
        });
    }, 1000);
  }

  document.addEventListener('DOMContentLoaded', function () {
    initializeDataIndex();
    bindCartIcon();
    bindSearch();
    bindCategoryFilter();
    bindPriceAndSort();
    bindProductCards();
    bindDetailControls();
    updateCartCount();
    initSaleCountdown();

    if (window.location.hash === '#sale') {
      var saleCheck = document.getElementById('saleCheck');
      if (saleCheck) saleCheck.checked = true;
    }

    applyFilters();
  });
})();
