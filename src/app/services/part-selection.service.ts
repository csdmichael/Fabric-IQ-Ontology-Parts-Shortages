import { Injectable } from '@angular/core';
import { BehaviorSubject, Observable } from 'rxjs';

@Injectable({
  providedIn: 'root'
})
export class PartSelectionService {
  private readonly selectedPartSubject: BehaviorSubject<string | null> = new BehaviorSubject<string | null>(null);

  get selectedPart$(): Observable<string | null> {
    return this.selectedPartSubject.asObservable();
  }

  get selectedPart(): string | null {
    return this.selectedPartSubject.value;
  }

  setSelectedPart(partNumber: string | null): void {
    this.selectedPartSubject.next(partNumber);
  }
}
