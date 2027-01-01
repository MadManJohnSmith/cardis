//! One shared sort for the whole crate. Each element type and comparator
//! that reaches `slice::sort*` costs its own copy of the standard library's
//! sort in `port_bg.wasm` (about 150 KB in all, against a size ceiling).
//! Here the standard stable sort is instantiated once, over indices with a
//! `dyn` comparator, and each caller only keeps the small reordering loop.
//!
//! The order is that of `slice::sort_by`: stable. A former `sort_unstable`
//! call sorts values with a total order, where equal values are identical,
//! so its result does not change either.

use std::cmp::Ordering;

/// Where each position takes its item from, in stable sorted order.
#[inline(never)]
fn permutation(len: usize, compare: &mut dyn FnMut(usize, usize) -> Ordering) -> Vec<usize> {
    let mut order: Vec<usize> = (0..len).collect();
    order.sort_by(|&a, &b| compare(a, b));
    order
}

pub(crate) trait SharedSort<T> {
    fn shared_sort(&mut self)
    where
        T: Ord;
    fn shared_sort_by(&mut self, compare: impl FnMut(&T, &T) -> Ordering);
    fn shared_sort_by_key<K: Ord>(&mut self, key: impl FnMut(&T) -> K);
}

impl<T> SharedSort<T> for [T] {
    fn shared_sort(&mut self)
    where
        T: Ord,
    {
        self.shared_sort_by(T::cmp);
    }

    fn shared_sort_by(&mut self, mut compare: impl FnMut(&T, &T) -> Ordering) {
        if self.len() < 2 {
            return;
        }
        let mut order = permutation(self.len(), &mut |a, b| compare(&self[a], &self[b]));
        // Follow each cycle of the permutation, moving items by swaps.
        for start in 0..order.len() {
            let mut current = start;
            loop {
                let source = order[current];
                order[current] = current;
                if source == start {
                    break;
                }
                self.swap(current, source);
                current = source;
            }
        }
    }

    fn shared_sort_by_key<K: Ord>(&mut self, mut key: impl FnMut(&T) -> K) {
        self.shared_sort_by(|a, b| key(a).cmp(&key(b)));
    }
}

#[cfg(test)]
mod tests {
    use super::SharedSort;

    #[test]
    fn same_order_as_the_standard_stable_sort() {
        let mut state = 1u32;
        for len in 0..200 {
            let items: Vec<(u32, usize)> = (0..len)
                .map(|index| {
                    state = state.wrapping_mul(48_271) % 2_147_483_647;
                    (state % 7, index)
                })
                .collect();
            let mut expected = items.clone();
            expected.sort_by_key(|item| item.0);
            let mut sorted = items.clone();
            sorted.shared_sort_by_key(|item| item.0);
            assert_eq!(sorted, expected);
            let mut whole = items.clone();
            whole.shared_sort();
            let mut expected = items;
            expected.sort();
            assert_eq!(whole, expected);
        }
    }

    #[test]
    fn nan_and_equal_keys_order_as_in_the_standard_sort() {
        let values = [
            2.0,
            f64::NAN,
            -0.0,
            0.0,
            -f64::NAN,
            2.0,
            f64::INFINITY,
            -1.0,
        ];
        let items: Vec<(f64, usize)> = values.into_iter().cycle().take(100).zip(0..).collect();
        let mut expected = items.clone();
        expected.sort_by(|a, b| a.0.total_cmp(&b.0));
        let mut sorted = items;
        sorted.shared_sort_by(|a, b| a.0.total_cmp(&b.0));
        let bits = |list: &[(f64, usize)]| -> Vec<(u64, usize)> {
            list.iter().map(|&(v, i)| (v.to_bits(), i)).collect()
        };
        assert_eq!(bits(&sorted), bits(&expected));
    }
}
