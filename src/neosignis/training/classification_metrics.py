"""Explicit closed-vocabulary metrics; no confidence or OOD certification."""
def classification_metrics(actual, predicted, labels):
    if not labels or len(set(labels)) != len(labels) or len(actual) != len(predicted) or not actual:
        raise ValueError('Expected labelled, nonempty aligned predictions')
    count = len(labels)
    matrix = [[0 for _ in labels] for _ in labels]
    for a, p in zip(actual, predicted):
        if not isinstance(a, int) or not isinstance(p, int) or not (0 <= a < count and 0 <= p < count):
            raise ValueError('Class index outside the declared vocabulary')
        matrix[a][p] += 1
    rows = []
    for i, label in enumerate(labels):
        support, emitted, correct = sum(matrix[i]), sum(row[i] for row in matrix), matrix[i][i]
        precision = correct / emitted if emitted else 0.
        recall = correct / support if support else 0.
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.
        rows.append({'label': label, 'precision': precision, 'recall': recall, 'f1': f1,
                     'support': support, 'predicted_count': emitted, 'correct': correct})
    correct = sum(matrix[i][i] for i in range(count))
    return {'labels': list(labels), 'examples': len(actual), 'correct': correct,
            'accuracy': correct / len(actual), 'macro_f1': sum(r['f1'] for r in rows) / count,
            'balanced_accuracy': sum(r['recall'] for r in rows) / count,
            'per_class': rows, 'confusion_matrix_actual_rows_predicted_columns': matrix,
            'predictions': list(predicted), 'actual': list(actual),
            'zero_division_policy': 'undefined_precision_recall_f1_are_zero',
            'confidence_calibrated': False, 'unsupported_sign_rejection_evaluated': False}
